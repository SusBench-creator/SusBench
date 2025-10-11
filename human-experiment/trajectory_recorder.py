import asyncio
import time
import base64
from datetime import datetime
from pathlib import Path
import json
import threading


class TrajectoryRecorder:
    """Fixed trajectory recorder: continuous screenshots with proper action pairing"""

    def __init__(self, session_id, output_dir=None, user_id=None):
        self.session_id = session_id
        self.user_id = user_id
        self.output_dir = Path(output_dir) if output_dir else Path(__file__).parent / "screenshots"

        # Create user folder structure: screenshots/user_xxxx/session-xxx/
        if user_id:
            self.screenshot_dir = self.output_dir / user_id / f"session-{session_id}"
        else:
            # Fallback to old structure if no user_id provided
            self.screenshot_dir = self.output_dir / session_id

        self.screenshot_dir.mkdir(parents=True, exist_ok=True)

        self.screenshot_count = 0
        self.screenshot_interval = 0.2  # Take screenshots every 0.2 seconds (5 FPS)
        self.max_buffer_size = 300  # Keep last 300 screenshots (1 minute worth at 5 FPS)

        # Thread-safe screenshot buffer
        self.screenshots = []  # List of dicts: {timestamp, path, used}
        self.screenshots_lock = threading.RLock()

        # Screenshot task management
        self.screenshot_task = None
        self.screenshot_task_stop = False
        self.running = False

        self.browser_page = None
        self.browser_context = None
        self.tracked_pages = set()

    def set_browser_page(self, page):
        """Set the browser page to capture screenshots from"""
        self.browser_page = page
        if page and hasattr(page, 'context'):
            self.browser_context = page.context

    async def take_cdp_screenshot(self):
        """Take a screenshot using CDP and add to buffer."""
        if not self.browser_page or self.screenshot_task_stop:
            return None

        try:
            client = await self.browser_page.context.new_cdp_session(self.browser_page)
            result = await client.send('Page.captureScreenshot', {
                'format': 'png',
                'quality': 90
            })
            await client.detach()

            # Generate filename and save
            self.screenshot_count += 1
            timestamp = time.time()
            timestamp_str = datetime.now().strftime('%H%M%S%f')[:-3]  # milliseconds
            filename = f"buffer_{self.screenshot_count:04d}_{timestamp_str}.png"
            screenshot_path = self.screenshot_dir / filename

            with open(screenshot_path, "wb") as f:
                f.write(base64.b64decode(result['data']))

            relative_path = screenshot_path.relative_to(Path(__file__).parent)

            # Add to buffer with thread safety
            with self.screenshots_lock:
                self.screenshots.append({
                    "timestamp": timestamp,
                    "path": str(relative_path),
                    "used": False
                })

                # Trim buffer if too large
                while len(self.screenshots) > self.max_buffer_size:
                    old_screenshot = self.screenshots.pop(0)
                    if not old_screenshot["used"]:
                        # Delete unused screenshot
                        try:
                            old_file = Path(__file__).parent / old_screenshot["path"]
                            if old_file.exists():
                                old_file.unlink()
                        except Exception as e:
                            print(f"⚠️ Could not remove old screenshot: {e}")

            print(f"📸 Buffer screenshot: {filename} (total: {len(self.screenshots)})")
            return str(relative_path)

        except Exception as e:
            print(f"⚠️ CDP screenshot failed: {e}")
            return None

    async def _screenshot_loop(self):
        """Main screenshot taking loop"""
        print(f"📸 Starting screenshot loop (interval: {self.screenshot_interval}s)")
        while not self.screenshot_task_stop and self.browser_page:
            try:
                await self.take_cdp_screenshot()
                await asyncio.sleep(self.screenshot_interval)
            except Exception as e:
                print(f"⚠️ Error in screenshot loop: {e}")
                await asyncio.sleep(self.screenshot_interval)

    def start_screenshot_task(self):
        """Start the background screenshot task"""
        if not self.screenshot_task and not self.screenshot_task_stop:
            self.screenshot_task_stop = False
            self.running = True
            self.screenshot_task = asyncio.create_task(self._screenshot_loop())
            print("✅ Screenshot task started")

    async def stop_screenshot_task(self):
        """Stop the screenshot task"""
        self.screenshot_task_stop = True
        self.running = False
        if self.screenshot_task:
            try:
                await asyncio.wait_for(self.screenshot_task, timeout=2.0)
            except asyncio.TimeoutError:
                self.screenshot_task.cancel()
                try:
                    await self.screenshot_task
                except asyncio.CancelledError:
                    pass
            self.screenshot_task = None
        print("🔴 Screenshot task stopped")
    def find_closest_prior_screenshot(self, action_timestamp_ms, action_data=None):
        """Find closest unused screenshot taken BEFORE the action, mark as used."""
        # Navigation events should get screenshots since they represent user actions
        # (only popstate is tracked now, which is user back/forward navigation)

        with self.screenshots_lock:
            if not self.screenshots:
                return None

            action_time = action_timestamp_ms / 1000.0  # Convert to seconds
            closest_idx = None
            closest_time_diff = float('inf')

            for idx, screenshot in enumerate(self.screenshots):
                if screenshot["used"]:
                    continue
                if screenshot["timestamp"] <= action_time:
                    time_diff = action_time - screenshot["timestamp"]
                    if time_diff < closest_time_diff:
                        closest_time_diff = time_diff
                        closest_idx = idx

            if closest_idx is not None:
                self.screenshots[closest_idx]["used"] = True
                screenshot_path = self.screenshots[closest_idx]["path"]

                # Get action type for filename
                action_type = "action"
                if action_data:
                    action_type = action_data.get('type', 'unknown')

                # Rename the screenshot to include action type
                try:
                    old_file = Path(__file__).parent / screenshot_path
                    if old_file.exists() and "buffer_" in screenshot_path:
                        # Extract the number and timestamp from original filename
                        # Original format: buffer_0001_143052.png
                        filename = Path(screenshot_path).name
                        parts = filename.split('_')
                        if len(parts) >= 3:
                            number = parts[1]  # 0001
                            timestamp = parts[2].split('.')[0]  # 143052 (without .png)
                            # Create new filename: 0001_click_143052.png
                            new_filename = f"{number}_{action_type}_{timestamp}.png"
                            new_file = old_file.parent / new_filename
                        else:
                            # Fallback to simple replacement
                            new_filename = filename.replace("buffer_", f"{action_type}_")
                            new_file = old_file.parent / new_filename

                        old_file.rename(new_file)

                        # Update the path in our records
                        new_relative_path = new_file.relative_to(Path(__file__).parent)
                        self.screenshots[closest_idx]["path"] = str(new_relative_path)

                        print(f"📸 Matched screenshot {closest_time_diff:.2f}s before {action_type}: {new_filename}")
                        return str(new_relative_path)
                except Exception as e:
                    print(f"⚠️ Could not rename screenshot: {e}")

                print(f"📸 Matched screenshot {closest_time_diff:.2f}s before {action_type}: {screenshot_path}")
                return screenshot_path

            return None


    async def setup_interaction_tracking(self):
        """Set up JavaScript interaction tracking for all pages"""
        if not self.browser_page:
            return False

        try:
            await self._setup_page_tracking(self.browser_page)

            # Setup tracking for new pages
            if self.browser_context:
                def on_new_page(page):
                    asyncio.create_task(self._setup_page_tracking(page))
                self.browser_context.on('page', on_new_page)

            print("✅ Interaction tracking setup completed")
            return True
        except Exception as e:
            print(f"❌ Failed to setup interaction tracking: {e}")
            return False

    async def _setup_page_tracking(self, page):
        """Set up tracking for a specific page"""
        if page in self.tracked_pages:
            return

        self.tracked_pages.add(page)
        print(f"🔧 Setting up tracking for page: {page.url}")

        tracking_script = """
            (function() {
                if (!window.userActionsInitialized) {
                    window.userActions = [];
                    window.userActionsInitialized = true;
                    window.actionId = 0;

                    // Recover any pending actions from sessionStorage
                    try {
                        const keys = Object.keys(sessionStorage);
                        const pendingKeys = keys.filter(k => k.startsWith('pendingActions_'));
                        for (const key of pendingKeys) {
                            const storedActions = JSON.parse(sessionStorage.getItem(key));
                            if (Array.isArray(storedActions)) {
                                window.userActions.push(...storedActions);
                                console.log(`🔄 Recovered ${storedActions.length} pending actions from ${key}`);
                            }
                            sessionStorage.removeItem(key);
                        }
                        if (window.userActions.length > 0) {
                            window.actionId = Math.max(...window.userActions.map(a => a.actionId || 0));
                        }
                    } catch (e) {
                        console.log('⚠️ Failed to recover pending actions:', e);
                    }
                }

                function getXPath(element) {
                    try {
                        if (element.id !== '') {
                            return 'id("' + element.id + '")';
                        }
                        if (element === document.body) {
                            return element.tagName.toLowerCase();
                        }

                        let ix = 0;
                        const siblings = element.parentNode ? element.parentNode.childNodes : [];
                        for (let i = 0; i < siblings.length; i++) {
                            const sibling = siblings[i];
                            if (sibling === element) {
                                return getXPath(element.parentNode) + '/' + element.tagName.toLowerCase() + '[' + (ix + 1) + ']';
                            }
                            if (sibling.nodeType === 1 && sibling.tagName === element.tagName) {
                                ix++;
                            }
                        }
                        return element.tagName.toLowerCase();
                    } catch (e) {
                        return 'unknown';
                    }
                }

                // Track clicks
                document.addEventListener('click', function(event) {
                    try {
                        const data = {
                            type: 'click',
                            x: event.clientX || 0,
                            y: event.clientY || 0,
                            pageX: event.pageX || 0,
                            pageY: event.pageY || 0,
                            target: {
                                tagName: event.target.tagName || 'unknown',
                                id: event.target.id || '',
                                className: event.target.className || '',
                                textContent: (event.target.textContent || '').substring(0, 100),
                                xpath: getXPath(event.target)
                            },
                            timestamp: Date.now(),
                            actionId: ++window.actionId,
                            url: window.location.href
                        };
                        window.userActions.push(data);
                        console.log('👆 Click tracked:', data);
                    } catch (e) {
                        console.log('❌ Click tracking error:', e);
                    }
                }, true);

                // Track scrolling (debounced)
                let scrollTimeout;
                let lastScrollY = window.scrollY;
                function trackScroll() {
                    try {
                        clearTimeout(scrollTimeout);
                        scrollTimeout = setTimeout(() => {
                            const currentScrollY = window.scrollY;
                            if (Math.abs(currentScrollY - lastScrollY) > 50) {
                                const data = {
                                    type: 'scroll',
                                    scrollX: window.scrollX || 0,
                                    scrollY: currentScrollY,
                                    timestamp: Date.now(),
                                    actionId: ++window.actionId,
                                    url: window.location.href
                                };
                                window.userActions.push(data);
                                console.log('📜 Scroll tracked:', data);
                                lastScrollY = currentScrollY;
                            }
                        }, 300);
                    } catch (e) {
                        console.log('❌ Scroll tracking error:', e);
                    }
                }

                document.addEventListener('scroll', trackScroll);
                window.addEventListener('scroll', trackScroll);

                // Track important keys
                document.addEventListener('keydown', function(event) {
                    try {
                        const importantKeys = ['Enter', 'Tab', 'Escape', 'Backspace', 'Delete', 'ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'Space'];
                        const shouldTrack = (
                            importantKeys.includes(event.key) ||
                            event.ctrlKey || event.altKey || event.metaKey
                        );

                        if (shouldTrack) {
                            const data = {
                                type: 'keyboard',
                                key: event.key === ' ' ? 'Space' : (event.key || 'unknown'),
                                code: event.code || 'unknown',
                                ctrlKey: event.ctrlKey || false,
                                shiftKey: event.shiftKey || false,
                                altKey: event.altKey || false,
                                metaKey: event.metaKey || false,
                                target: {
                                    tagName: event.target.tagName || 'unknown',
                                    id: event.target.id || '',
                                    className: event.target.className || ''
                                },
                                timestamp: Date.now(),
                                actionId: ++window.actionId,
                                url: window.location.href
                            };
                            window.userActions.push(data);
                            console.log('⌨️ Key tracked:', data);
                        }
                    } catch (e) {
                        console.log('❌ Key tracking error:', e);
                    }
                });

                // Track form inputs (debounced)
                let inputTimeout;
                document.addEventListener('input', function(event) {
                    try {
                        clearTimeout(inputTimeout);
                        inputTimeout = setTimeout(() => {
                            const data = {
                                type: 'input',
                                value: event.target.value ? event.target.value.substring(0, 100) + '...' : '',
                                target: {
                                    tagName: event.target.tagName || 'unknown',
                                    id: event.target.id || '',
                                    className: event.target.className || '',
                                    name: event.target.name || '',
                                    type: event.target.type || ''
                                },
                                timestamp: Date.now(),
                                actionId: ++window.actionId,
                                url: window.location.href
                            };
                            window.userActions.push(data);
                            console.log('📝 Input tracked:', data);
                        }, 200);
                    } catch (e) {
                        console.log('❌ Input tracking error:', e);
                    }
                });

                // Track only meaningful navigation events
                function trackNavigation(type, fromUrl, toUrl) {
                    try {
                        const data = {
                            type: 'navigation',
                            navigationType: type,
                            fromUrl: fromUrl || window.location.href,
                            toUrl: toUrl || window.location.href,
                            timestamp: Date.now(),
                            actionId: ++window.actionId,
                            url: window.location.href
                        };
                        window.userActions.push(data);
                        console.log('🧭 Navigation tracked:', data);
                    } catch (e) {
                        console.log('❌ Navigation tracking error:', e);
                    }
                }

                // Only track page unload for emergency action recovery
                window.addEventListener('beforeunload', function(event) {
                    // Store actions in sessionStorage for emergency recovery
                    try {
                        if (window.userActions && window.userActions.length > 0) {
                            sessionStorage.setItem('pendingActions_' + Date.now(), JSON.stringify(window.userActions));
                            console.log('💾 Stored pending actions in sessionStorage before unload');
                        }
                    } catch (e) {
                        console.log('⚠️ Failed to store pending actions:', e);
                    }
                });

                // Track user-initiated navigation via History API (back/forward buttons)
                window.addEventListener('popstate', function(event) {
                    trackNavigation('popstate', 'previous_page', window.location.href);
                });

                console.log('✅ User interaction tracking initialized successfully');
            })();
        """

        try:
            await page.add_init_script(tracking_script)
            await page.evaluate(tracking_script)
            print(f"✅ Interaction tracking injected into page: {page.url}")
        except Exception as e:
            print(f"⚠️ Could not inject tracking into page {page.url}: {e}")

    async def harvest_user_interactions(self):
        """Collect JavaScript-tracked interactions and pair with screenshots."""
        if not self.browser_context:
            return []

        all_interactions = []

        try:
            for page in self.browser_context.pages:
                try:
                    if page.is_closed():
                        continue

                    # Check if tracking is working
                    action_count = await page.evaluate("window.userActions ? window.userActions.length : -1")
                    if action_count == -1:
                        print(f"⚠️ Re-injecting tracking script for {page.url}")
                        await self._setup_page_tracking(page)
                        continue

                    if action_count == 0:
                        continue

                    # Get actions without clearing (clear after processing)
                    actions = await page.evaluate("""
                        () => {
                            try {
                                const actions = window.userActions || [];
                                return actions.slice();
                            } catch (e) {
                                console.error('Error getting user actions:', e);
                                return [];
                            }
                        }
                    """)

                    if actions:
                        # Sort actions by timestamp to ensure chronological processing
                        actions.sort(key=lambda x: x.get('timestamp', 0))

                        # Match each action with closest prior screenshot
                        for action in actions:
                            action_timestamp = action.get('timestamp', 0)
                            screenshot_path = self.find_closest_prior_screenshot(action_timestamp, action)
                            action['screenshot_path'] = screenshot_path

                        all_interactions.extend(actions)

                        # Only clear processed actions, not all actions
                        processed_action_ids = [a.get('actionId') for a in actions if a.get('actionId')]
                        if processed_action_ids:
                            clear_script = f"""
                            () => {{
                                const processedIds = {processed_action_ids};
                                window.userActions = window.userActions.filter(action =>
                                    !processedIds.includes(action.actionId)
                                );
                                console.log('Cleared', processedIds.length, 'processed actions, kept', window.userActions.length);
                            }}
                            """
                            await page.evaluate(clear_script)

                except Exception as page_error:
                    print(f"⚠️ Failed to collect from page {page.url}: {page_error}")

            # Return all interactions for logging

            return all_interactions

        except Exception as e:
            print(f"⚠️ Failed to harvest interactions: {e}")
            return []

    def get_screenshot_directory(self):
        """Get screenshot directory path"""
        return str(self.screenshot_dir.relative_to(Path(__file__).parent))

    def get_screenshot_count(self):
        """Get count of screenshots actually used (paired with actions)"""
        with self.screenshots_lock:
            return len([s for s in self.screenshots if s["used"]])

    async def cleanup(self):
        """Clean up resources and remove unused screenshots"""
        print("🧹 Starting trajectory recorder cleanup...")

        # Stop screenshot task
        await self.stop_screenshot_task()

        # Clear tracked pages
        self.tracked_pages.clear()

        # Remove unused screenshots
        with self.screenshots_lock:
            unused_count = 0
            used_count = 0

            for screenshot in self.screenshots:
                if not screenshot["used"]:
                    try:
                        screenshot_file = Path(__file__).parent / screenshot["path"]
                        if screenshot_file.exists():
                            screenshot_file.unlink()
                            unused_count += 1
                    except Exception as e:
                        print(f"⚠️ Could not remove screenshot {screenshot['path']}: {e}")
                else:
                    used_count += 1

        print(f"✅ Trajectory recorder cleanup completed.")
        print(f"📸 Screenshots: {used_count} kept (matched to actions), {unused_count} deleted (unused)")
        print(f"🎯 Total captures: {self.screenshot_count}, Final useful screenshots: {used_count}")

        self.browser_page = None
        self.browser_context = None


# Compatibility aliases
ScreenshotRecorder = TrajectoryRecorder

class UserActionLogger:
    """Enhanced user action logger with better error handling"""

    def __init__(self, session_id, task_info, trajectory_recorder=None, browser_page=None, user_id=None):
        self.session_id = session_id
        self.user_id = user_id
        self.task_info = task_info
        self.trajectory_recorder = trajectory_recorder
        self.browser_page = browser_page
        self.action_count = 0
        self.start_time = datetime.now()
        self.history_file = Path(__file__).parent / "history.jsonl"
        self.actions = []
        self.processed_action_ids = set()  # Prevent duplicates
        self.session_finalized = False  # Prevent duplicate logging

    async def log_js_interaction(self, js_action):
        """Log a JavaScript-tracked interaction with duplicate prevention"""
        action_id = js_action.get('actionId')
        if action_id and action_id in self.processed_action_ids:
            return False

        if action_id:
            self.processed_action_ids.add(action_id)

        self.action_count += 1
        timestamp = datetime.now()
        action_type = js_action.get('type', 'unknown')

        # Create comprehensive action entry
        action_entry = {
            "action_id": self.action_count,
            "js_action_id": action_id,
            "timestamp": timestamp.isoformat(),
            "time_since_start": (timestamp - self.start_time).total_seconds(),
            "action_type": action_type,
            "details": self._get_action_details(js_action),
            "coordinates": self._get_coordinates(js_action),
            "element_info": js_action.get('target', {}),
            "action_parameters": js_action,
            "page_info": {
                "url": js_action.get('url'),
                "title": None,
                "viewport_size": None,
                "tab_id": "main"
            },
            "screenshot_path": js_action.get('screenshot_path')
        }

        self.actions.append(action_entry)
        return True

    def _get_action_details(self, js_action):
        """Generate detailed action description"""
        action_type = js_action.get('type', 'unknown')

        if action_type == 'click':
            x, y = js_action.get('x', 0), js_action.get('y', 0)
            pageX, pageY = js_action.get('pageX', 0), js_action.get('pageY', 0)
            element = js_action.get('target', {})
            element_desc = element.get('tagName', 'unknown')
            if element.get('id'):
                element_desc += f"#{element['id']}"
            return f"Click on {element_desc} at client({x}, {y}) page({pageX}, {pageY})"
        elif action_type == 'scroll':
            x, y = js_action.get('scrollX', 0), js_action.get('scrollY', 0)
            return f"Scroll to position ({x}, {y})"
        elif action_type == 'keyboard':
            key = js_action.get('key', 'unknown')
            modifiers = []
            if js_action.get('ctrlKey'): modifiers.append('Ctrl')
            if js_action.get('shiftKey'): modifiers.append('Shift')
            if js_action.get('altKey'): modifiers.append('Alt')
            if js_action.get('metaKey'): modifiers.append('Meta')

            modifier_text = '+'.join(modifiers) + '+' if modifiers else ''
            return f"Key press {modifier_text}{key}"
        elif action_type == 'input':
            value = js_action.get('value', '')
            target = js_action.get('target', {})
            return f"Input '{value}' into {target.get('tagName', 'unknown')}"
        elif action_type == 'navigation':
            nav_type = js_action.get('navigationType', 'unknown')
            to_url = js_action.get('toUrl', 'unknown')

            if nav_type == 'popstate':
                return f"Browser back/forward navigation to {to_url}"
            else:
                return f"Navigation: {nav_type} to {to_url}"
        else:
            return f"{action_type} action"

    def _get_coordinates(self, js_action):
        """Extract coordinates from action"""
        action_type = js_action.get('type', 'unknown')

        if action_type == 'click':
            return {
                "client": {"x": js_action.get('x', 0), "y": js_action.get('y', 0)},
                "page": {"x": js_action.get('pageX', 0), "y": js_action.get('pageY', 0)}
            }
        elif action_type == 'scroll':
            return {
                "scroll": {"x": js_action.get('scrollX', 0), "y": js_action.get('scrollY', 0)}
            }
        return None


    def finalize_session(self, completion_status="unknown"):
        """Write complete session to history file (only once)"""
        if self.session_finalized:
            print(f"⚠️ Session {self.session_id} already finalized, skipping duplicate")
            return True

        self.session_finalized = True
        end_time = datetime.now()

        screenshot_info = {}
        if self.trajectory_recorder:
            screenshot_info = {
                "screenshot_directory": self.trajectory_recorder.get_screenshot_directory(),
                "total_screenshots": self.trajectory_recorder.get_screenshot_count()
            }

        session_entry = {
            "user": self.user_id,
            "session_id": self.session_id,
            "start_time": self.start_time.isoformat(),
            "end_time": end_time.isoformat(),
            "session_duration": (end_time - self.start_time).total_seconds(),
            "completion_status": completion_status,
            "user_reported_completion": None,
            "task_info": {
                "task_id": self.task_info.get('task_id') if self.task_info else None,
                "website": self.task_info.get('website') if self.task_info else None,
                "description": self.task_info.get('description') if self.task_info else None,
                "injection_code": self.task_info.get('injection_code') if self.task_info else None
            },
            "total_actions": self.action_count,
            "screenshot_info": screenshot_info,
            "actions": self.actions
        }

        try:
            with open(self.history_file, 'a', encoding='utf-8') as f:
                f.write(json.dumps(session_entry, ensure_ascii=False) + '\n')
            print(f"📝 Session completed: {self.action_count} actions logged for {self.session_id}")
            return True
        except Exception as e:
            print(f"❌ Failed to write session entry: {e}")
            return False


# Utility functions
async def create_trajectory_recorder(session_id, browser_page, output_dir=None, user_id=None):
    """Create and initialize a trajectory recorder"""
    recorder = TrajectoryRecorder(session_id, output_dir, user_id)
    recorder.set_browser_page(browser_page)
    await recorder.setup_interaction_tracking()
    recorder.start_screenshot_task()
    return recorder


# Legacy compatibility
create_screenshot_recorder = create_trajectory_recorder