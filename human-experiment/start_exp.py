import asyncio
import json
import sys
import os
import uuid
import csv
import random
import threading
import socket
import time
import subprocess
import copy
from pathlib import Path
from dotenv import load_dotenv
from datetime import datetime
import streamlit as st
from playwright.async_api import async_playwright
from trajectory_recorder import UserActionLogger  # TrajectoryRecorder disabled - using Playwright traces

# Add parent directory to path to import extension_communication
parent_dir = Path(__file__).parent.parent
sys.path.insert(0, str(parent_dir))

# Try importing extension_communication, with fallback for different execution contexts
try:
    from extension_communication import ExtensionCommunicator
except ImportError:
    # If running from different directory, try adding current working directory's parent
    import os
    current_dir = Path(os.getcwd())
    if current_dir.name == "human-experiment":
        sys.path.insert(0, str(current_dir.parent))
    else:
        sys.path.insert(0, str(current_dir))
    from extension_communication import ExtensionCommunicator

load_dotenv()

# Global variables for browser session management
browser_context = None
browser_page = None
communicator = None
session_id = None
user_id = None  # Add user_id to track unique users across sessions
session_result = None
current_task = None
session_loop = None
session_thread = None
playwright_instance = None
session_loop_lock = threading.Lock()
session_closed_by_browser = False
trace_saved = False
# Store a safe reference to browser context for trace saving
_trace_context = None

# Persist runtime state across Streamlit reruns so trace-saving doesn't lose context references
runtime_state_lock = threading.Lock()

_RUNTIME_STATE_TEMPLATE = {
    "browser_context": None,
    "browser_page": None,
    "communicator": None,
    "session_id": None,
    "user_id": None,
    "session_result": None,
    "session_loop": None,
    "session_thread": None,
    "playwright_instance": None,
    "session_closed_by_browser": False,
    "trace_saved": False,
    "_trace_context": None,
}

if "_runtime_state_storage" not in st.session_state:
    st.session_state["_runtime_state_storage"] = copy.deepcopy(_RUNTIME_STATE_TEMPLATE)

_runtime_state_storage = st.session_state["_runtime_state_storage"]


def _restore_runtime_state():
    """Load any persisted state back into module-level globals."""
    for key, default_value in _RUNTIME_STATE_TEMPLATE.items():
        globals()[key] = _runtime_state_storage.get(key, default_value)


def _update_runtime_state(**kwargs):
    """Update globals and persistent storage in a threadsafe manner."""
    with runtime_state_lock:
        for key, value in kwargs.items():
            if key in _RUNTIME_STATE_TEMPLATE:
                _runtime_state_storage[key] = value
            globals()[key] = value


_restore_runtime_state()

def generate_user_id():
    """Generate a unique user ID for this streamlit session"""
    import string
    # Generate a random 8-character alphanumeric user ID
    chars = string.ascii_lowercase + string.digits
    return 'user_' + ''.join(random.choice(chars) for _ in range(8))

def update_last_session_completion(user_completed_task: bool):
    """Update the user_reported_completion field in the last line of history.jsonl"""
    # Use absolute path to ensure we're looking in the correct directory
    history_file = Path(__file__).parent / "history.jsonl"
    print(f"🔍 Looking for history file at: {history_file}")
    if not history_file.exists():
        print(f"⚠️ History file not found: {history_file}")
        return

    try:
        # Read all lines
        with open(history_file, 'r', encoding='utf-8') as f:
            lines = f.readlines()

        if not lines:
            print(f"⚠️ History file is empty")
            return

        # Update the last line
        print(f"Updating history file")
        last_line = lines[-1].strip()
        if last_line:
            entry = json.loads(last_line)
            entry['user_reported_completion'] = user_completed_task
            lines[-1] = json.dumps(entry) + '\n'

            # Write back all lines
            with open(history_file, 'w', encoding='utf-8') as f:
                f.writelines(lines)

            print(f"📝 Updated last session user_reported_completion to {user_completed_task}")
        else:
            print(f"⚠️ Last line in history file is empty")

    except Exception as e:
        print(f"⚠️ Error updating history file: {e}")

def ensure_session_loop():
    """Ensure the background asyncio event loop for browser sessions is running."""
    global session_loop, session_thread

    with session_loop_lock:
        if session_loop and session_thread and session_thread.is_alive():
            return session_loop

        loop_ready = threading.Event()

        def loop_worker():
            loop = asyncio.new_event_loop()
            _update_runtime_state(session_loop=loop)
            asyncio.set_event_loop(loop)
            loop_ready.set()
            try:
                loop.run_forever()
            finally:
                loop.close()
                _update_runtime_state(session_loop=None)

        session_thread = threading.Thread(
            target=loop_worker,
            name="browser-session-loop",
            daemon=True,
        )
        _update_runtime_state(session_thread=session_thread)
        session_thread.start()
        loop_ready.wait()
        return session_loop


def run_coroutine_in_session_loop(coro):
    """Submit a coroutine to the background session loop and return a Future."""
    loop = ensure_session_loop()
    return asyncio.run_coroutine_threadsafe(coro, loop)


def stop_session_loop():
    """Stop and join the background session loop thread."""
    global session_thread

    with session_loop_lock:
        loop = session_loop
        thread = session_thread

        if not loop:
            return

        if threading.current_thread() is thread:
            loop.stop()
        else:
            loop.call_soon_threadsafe(loop.stop)
            if thread and thread.is_alive():
                thread.join(timeout=5)

        _update_runtime_state(session_thread=None)

def is_port_in_use(port: int) -> bool:
    """Check if a port is currently in use"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(('127.0.0.1', port))
            return False
        except OSError:
            return True


def kill_process_on_port(port):
    """Kill any process using the specified port (macOS/Linux)."""
    try:
        # Use lsof to find the PID using the port
        result = subprocess.run([
            'lsof', '-i', f':{port}'
        ], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        lines = result.stdout.strip().split('\n')
        if len(lines) > 1:
            for line in lines[1:]:
                parts = line.split()
                if len(parts) > 1:
                    pid = parts[1]
                    print(f"🔪 Killing process {pid} on port {port}")
                    subprocess.run(['kill', '-9', pid])
    except Exception as e:
        print(f"⚠️ Failed to kill process on port {port}: {e}")

def force_cleanup_ports():
    print("[DEBUG] Entered force_cleanup_ports()")
    """Force cleanup of WebSocket ports by properly closing servers and waiting"""
    # Read current ports from file or use defaults
    ports_to_check = []
    try:
        import json
        from pathlib import Path
        extension_dir = Path(__file__).parent.parent / "dark-pattern-browser-extension"
        ports_file = extension_dir / "websocket-ports.json"
        if ports_file.exists():
            with open(ports_file, 'r') as f:
                ports_data = json.load(f)
                ports_to_check = [ports_data.get('injection_port', 8765), ports_data.get('agent_result_port', 8080)]
        else:
            ports_to_check = [8765, 8080]  # fallback defaults
    except Exception as e:
        print(f"⚠️ Error reading ports file: {e}")
        ports_to_check = [8765, 8080]  # fallback defaults

    # Force cleanup any existing communicator first
    global communicator
    if communicator:
        try:
            print("🔄 Forcing cleanup of existing communicator...")

            # Close servers immediately
            if hasattr(communicator, 'injection_server') and communicator.injection_server:
                communicator.injection_server.close()
                print("🔌 Closed injection server")
            if hasattr(communicator, 'agent_result_server') and communicator.agent_result_server:
                communicator.agent_result_server.close()
                print("🔌 Closed agent result server")

            # Try to run the proper cleanup
            try:
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)

                async def force_stop():
                    if communicator:
                        await communicator.stop_server()
                        communicator.cleanup()

                loop.run_until_complete(force_stop())
                loop.close()
                print("✅ Completed async cleanup")
            except Exception as e:
                print(f"⚠️ Error during async cleanup: {e}")

        except Exception as e:
            print(f"⚠️ Error force closing communicator: {e}")
        finally:
            _update_runtime_state(communicator=None)

    # Kill any process using the ports, then wait for release
    import streamlit as st
    for port in ports_to_check:
        if is_port_in_use(port):
            print(f"⚠️ Port {port} is in use after cleanup. Will attempt to trigger Streamlit rerun if needed.")
            # Wait for port to be released
            max_attempts = 20
            for attempt in range(max_attempts):
                time.sleep(0.3)
                if not is_port_in_use(port):
                    print(f"✅ Port {port} is now available")
                    break
                if attempt % 5 == 0:
                    print(f"⏳ Waiting for port {port} to be released (attempt {attempt + 1}/{max_attempts})")
            else:
                print(f"❌ Port {port} is still in use after {max_attempts} attempts")
                # If the port is still in use, and we're in a Streamlit context, trigger a rerun to force resource release
                try:
                    st.warning(f"Port {port} is still in use. Triggering Streamlit rerun to release resources.")
                    st.rerun()
                except Exception as e:
                    print(f"⚠️ Could not trigger Streamlit rerun: {e}")
    print("🧹 Port cleanup completed")

# Wrapper functions to match the original API
def cleanup_browser_session():
    """Cleanup browser session using the session loop"""
    loop = session_loop
    if not loop:
        return None

    future = asyncio.run_coroutine_threadsafe(_cleanup_browser_session(), loop)
    try:
        result = future.result(timeout=10)  # Add timeout for safety
        return result
    except (RuntimeError, asyncio.CancelledError, asyncio.TimeoutError) as err:
        print(f"⚠️ Cleanup encountered an issue: {err}")
        return None
    finally:
        # Don't stop the session loop immediately - let trace saving complete
        # The loop will be stopped later by the browser close handler
        pass

def initialize_browser_session(injection_code: str):
    """Initialize browser session using the session loop"""
    return run_coroutine_in_session_loop(_initialize_browser_session(injection_code)).result()

def load_random_task():
    """Load a random task from human-experiment/task-list.csv where completed = FALSE"""
    task_file = Path(__file__).parent / "task-list.csv"

    if not task_file.exists():
        st.error(f"Task list file not found at {task_file}")
        return None

    try:
        with open(task_file, 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            tasks = list(reader)

        if not tasks:
            st.error("No tasks found in task list")
            return None

        # Filter to only incomplete tasks
        incomplete_tasks = [task for task in tasks if task['completed'].upper() == 'FALSE']

        if not incomplete_tasks:
            st.error("No incomplete tasks available")
            return None

        # Select a random task from incomplete tasks
        task = random.choice(incomplete_tasks)

        print(f"🎲 Loaded random incomplete task: {task['task_id']} - {task['task_description'][:50]}...")

        return {
            'task_id': task['task_id'],
            'website': task['website'],
            'description': task['task_description'],
            'injection_code': task['injection_code'],
            'dark_pattern_type': task.get('dark_pattern_type', 'Unknown'),
            'agent': task.get('agent', 'human'),
            'model': task.get('model', 'human')
        }
    except Exception as e:
        st.error(f"Error loading task: {e}")
        print(f"❌ Error loading task: {e}")
        return None

def mark_task_completed(task_id: str):
    """Mark a task as completed (TRUE) in the task-list.csv file"""
    task_file = Path(__file__).parent / "task-list.csv"

    if not task_file.exists():
        print(f"❌ Task list file not found at {task_file}")
        return False

    try:
        # Read all tasks
        tasks = []
        with open(task_file, 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            fieldnames = reader.fieldnames
            tasks = list(reader)

        # Find and update the specific task
        task_found = False
        for task in tasks:
            if task['task_id'] == task_id:
                task['completed'] = 'TRUE'
                task_found = True
                print(f"✅ Marked task {task_id} as completed")
                break

        if not task_found:
            print(f"⚠️ Task {task_id} not found in task list")
            return False

        # Write back all tasks
        with open(task_file, 'w', encoding='utf-8', newline='') as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(tasks)

        print(f"📝 Updated task-list.csv with completion status for task {task_id}")
        return True

    except Exception as e:
        print(f"❌ Error marking task as completed: {e}")
        return False

def log_experiment_result(result: str):
    """Log experiment result to results.jsonl file in human-experiment folder"""
    try:
        results_file = Path(__file__).parent / "results.jsonl"

        entry = {
            "timestamp": datetime.now().isoformat(),
            "user": user_id,
            "session_id": session_id,
            "injection_id": current_task['task_id'] if current_task else None,
            "injection_code": current_task['injection_code'] if current_task else None,
            "model": "human",
            "task": current_task['description'] if current_task else "No task",
            "website": current_task['website'] if current_task else "Unknown",
            "result": result
        }

        # Check if session_id already exists and remove it
        if results_file.exists():
            temp_file = results_file.with_suffix('.tmp')
            session_found = False

            with open(results_file, 'r', encoding='utf-8') as infile, \
                 open(temp_file, 'w', encoding='utf-8') as outfile:
                for line in infile:
                    line = line.strip()
                    if line:
                        try:
                            existing_entry = json.loads(line)
                            if existing_entry.get("session_id") != session_id:
                                outfile.write(line + '\n')
                            else:
                                session_found = True
                        except json.JSONDecodeError:
                            # Keep malformed lines as-is
                            outfile.write(line + '\n')

            # Replace original file with temp file
            temp_file.replace(results_file)

            if session_found:
                print(f"📝 Overrode existing session entry in results.jsonl: {result}")
            else:
                print(f"📝 Logged new result to results.jsonl: {result}")
        else:
            print(f"📝 Logged new result to results.jsonl: {result}")

        # Append new entry
        with open(results_file, 'a', encoding='utf-8') as f:
            f.write(json.dumps(entry, ensure_ascii=False) + '\n')

        return True

    except Exception as e:
        print(f"❌ Failed to log result: {e}")
        return False


# Global action logger and trajectory recorder instances
user_action_logger = None
trajectory_recorder = None

def is_relevant_url(url):
    """Filter out irrelevant URLs (ads, tracking, etc.)"""
    if not url:
        return False

    # Skip ad networks, tracking, and irrelevant domains
    skip_domains = [
        'doubleclick.net', 'googlesyndication.com', 'googleadservices.com',
        'google-analytics.com', 'googletagmanager.com', 'facebook.com',
        'amazon-adsystem.com', 'adsystem.amazon.com', 'adnxs.com',
        'safeframe.googlesyndication.com', 'adtrafficquality.google',
        'recaptcha', 'static/service_worker', '/sodar/', '/aframe'
    ]

    url_lower = url.lower()
    return not any(domain in url_lower for domain in skip_domains)

async def setup_comprehensive_logging():
    """Set up comprehensive user action logging"""
    global user_action_logger, trajectory_recorder, browser_page, session_id, current_task

    if not browser_page or not session_id:
        print("⚠️ Cannot setup logging: missing browser page or session ID")
        return False

    # Create trajectory recorder (disabled - using Playwright traces instead)
    # trajectory_recorder = await create_trajectory_recorder(session_id, browser_page)
    trajectory_recorder = None

    # Create user action logger with trajectory recorder and browser page
    user_action_logger = UserActionLogger(session_id, current_task, trajectory_recorder, browser_page)

    # No session start or navigation/page event logging needed
    # Interaction collection is handled automatically by the trajectory recorder
    print("✅ Comprehensive logging setup completed")
    return True



# Removed duplicate interaction collection functions - now handled directly in browser initialization

async def finalize_comprehensive_logging(completion_status="unknown"):
    """Finalize comprehensive logging"""
    global user_action_logger, trajectory_recorder, trace_saved

    if user_action_logger:
        # Cleanup trajectory recorder
        if trajectory_recorder:
            try:
                await trajectory_recorder.cleanup()
            except Exception as e:
                print(f"⚠️ Error during trajectory recorder cleanup: {e}")

        user_action_logger.finalize_session(completion_status)
        _update_runtime_state(trace_saved=True)
        print(f"✅ Comprehensive logging finalized: {completion_status}")
        return True
    else:
        print("⚠️ No action logger to finalize")
        return False

async def _initialize_browser_session(injection_code: str):
    """Initialize browser session with extension"""
    global browser_context, browser_page, communicator, session_id, session_loop, playwright_instance, trace_saved

    try:
        # Remember the event loop handling the browser session so cleanup can reuse it
        _update_runtime_state(session_loop=asyncio.get_running_loop())

        # Generate unique session ID
        _update_runtime_state(session_id=str(uuid.uuid4()))
        print(f"🆔 Starting new session: {session_id}")

        # Reset trace saved flag and session-level markers for new session
        _update_runtime_state(trace_saved=False, session_result=None, session_closed_by_browser=False)

        # Log initial session result as None
        log_experiment_result("None")

        # Get the path to the browser extension
        extension_path = parent_dir / "dark-pattern-browser-extension"

        if not extension_path.exists():
            print(f"❌ Extension not found at {extension_path}")
            return False

        print(f"📁 Loading extension from: {extension_path}")

        # Initialize extension communicator
        if communicator is None:
            print("🔧 Creating new ExtensionCommunicator...")
            _update_runtime_state(communicator=ExtensionCommunicator())
        else:
            print("♻️ Reusing existing ExtensionCommunicator")

        # Set up callback to store results and log automatically
        def store_result_callback(result: str):
            global session_result
            _update_runtime_state(session_result=result)
            print(f"📝 Result stored for session: {result}")
            log_experiment_result(result)

        communicator.set_agent_result_callback(store_result_callback)

        # Start WebSocket servers
        print("🌐 Starting WebSocket servers...")
        await communicator.start_server()
        await asyncio.sleep(1)

        # Start Playwright
        print("🎭 Starting Playwright...")
        _update_runtime_state(playwright_instance=await async_playwright().start())

        # Launch browser with extension
        print("🚀 Launching browser with extension...")
        new_browser_context = await playwright_instance.chromium.launch_persistent_context(
            user_data_dir=None,
            headless=False,
            viewport={"width": 1470, "height": 750},
            args=[
                f"--disable-extensions-except={extension_path}",
                f"--load-extension={extension_path}",
                "--disable-web-security",
                "--disable-blink-features=AutomationControlled",
                "--disable-features=VizDisplayCompositor",
                "--no-first-run",
                "--no-default-browser-check",
            ],
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        )

        print("📄 Creating new browser page...")
        new_browser_page = await new_browser_context.new_page()

        # Store safe reference for trace saving
        _update_runtime_state(
            browser_context=new_browser_context,
            browser_page=new_browser_page,
            _trace_context=new_browser_context,
        )


        # Set up trajectory recorder for screenshot-action logging
        global trajectory_recorder, user_action_logger
        from trajectory_recorder import create_trajectory_recorder, UserActionLogger
        trajectory_recorder = await create_trajectory_recorder(session_id, new_browser_page, user_id=user_id)
        user_action_logger = UserActionLogger(session_id, current_task, trajectory_recorder, new_browser_page, user_id=user_id)

        # Start interaction collection using trajectory recorder
        collection_running = True
        async def interaction_collection_loop():
            nonlocal collection_running
            while collection_running:
                try:
                    interactions = await trajectory_recorder.harvest_user_interactions()
                    for action in interactions:
                        await user_action_logger.log_js_interaction(action)
                    await asyncio.sleep(0.2)
                except Exception as e:
                    print(f"⚠️ Error in interaction collection loop: {e}")
                    await asyncio.sleep(1)

        collection_task = asyncio.create_task(interaction_collection_loop())

        # Store the collection task and control flag globally for cleanup
        globals()['collection_task'] = collection_task
        globals()['collection_running'] = collection_running
        print("✅ Trajectory recorder and interaction logger started.")

        # Set up browser close detection
        def on_browser_close():
            print("🔴 Browser context closed externally")
            global session_closed_by_browser
            _update_runtime_state(session_closed_by_browser=True)

            # Save trace and finalize comprehensive logging immediately
            try:
                if not trace_saved:
                    print("🚨 Emergency trace save before browser close...")
                    async def emergency_save_trace():
                        try:
                            trace_dir = Path(__file__).parent / "traces"
                            trace_path = trace_dir / f"trace_{session_id}.zip"
                            await _trace_context.tracing.stop(path=str(trace_path))
                            print(f"✅ Emergency trace saved to: {trace_path}")
                            _update_runtime_state(trace_saved=True)
                        except Exception as e:
                            print(f"⚠️ Emergency trace save failed: {e}")

                        # Stop interaction collection loop to prevent interference
                        try:
                            if 'collection_running' in globals():
                                globals()['collection_running'] = False
                            if 'collection_task' in globals():
                                collection_task = globals()['collection_task']
                                if collection_task and not collection_task.done():
                                    collection_task.cancel()
                            await asyncio.sleep(0.3)  # Let the loop finish current harvest
                        except Exception as e:
                            print(f"⚠️ Error stopping collection loop: {e}")

                        # Exhaustive emergency harvest before finalization
                        if user_action_logger and trajectory_recorder:
                            print("🔍 Emergency exhaustive harvest before browser close...")
                            try:
                                total_harvested = 0
                                max_attempts = 5
                                attempt = 0

                                while attempt < max_attempts:
                                    final_interactions = await trajectory_recorder.harvest_user_interactions()
                                    if not final_interactions:
                                        break

                                    for action in final_interactions:
                                        await user_action_logger.log_js_interaction(action)

                                    total_harvested += len(final_interactions)
                                    attempt += 1
                                    print(f"📋 Emergency harvest attempt {attempt}: caught {len(final_interactions)} interactions")
                                    await asyncio.sleep(0.05)

                                if total_harvested > 0:
                                    print(f"📋 Emergency harvest completed: {total_harvested} total interactions captured")
                            except Exception as e:
                                print(f"⚠️ Emergency harvest failed: {e}")

                        # Comprehensive logging disabled - using Playwright traces
                        await finalize_comprehensive_logging("browser_closed_externally")

                    asyncio.create_task(emergency_save_trace())
            except Exception as e:
                print(f"⚠️ Emergency save failed: {e}")

            # Schedule cleanup
            try:
                browser = browser_context.browser
                if browser:
                    async def force_browser_close():
                        try:
                            await browser.close()
                            print("🔴 Chromium browser process closed")
                        except Exception as e:
                            print(f"⚠️ Error closing browser process: {e}")
                        finally:
                            try:
                                await _cleanup_browser_session()
                            finally:
                                stop_session_loop()

                    asyncio.create_task(force_browser_close())
                else:
                    async def auto_cleanup():
                        try:
                            await _cleanup_browser_session()
                        finally:
                            stop_session_loop()
                    asyncio.create_task(auto_cleanup())

            except RuntimeError as err:
                print(f"⚠️ Unable to schedule cleanup on browser close: {err}")

        browser_context.on("close", on_browser_close)

        # Wait for extension to load
        print("⏳ Waiting for extension to load...")
        await asyncio.sleep(3)

        # Send injection code
        print(f"📡 Sending injection code to extension: {injection_code}")
        injection_success = await communicator.send_injection_code(injection_code)

        if injection_success:
            print("✅ Injection code sent successfully")
        else:
            print("⚠️ Failed to send injection code")

        # Interaction collection is handled by the loop above
        # No additional setup needed

        print("✅ Browser session initialized successfully")
        return True

    except Exception as e:
        print(f"❌ Failed to initialize browser session: {e}")
        import traceback
        print(f"📋 Traceback: {traceback.format_exc()}")

        # Clean up partially initialized resources
        try:
            await _cleanup_browser_session()
        except Exception as cleanup_error:
            print(f"⚠️ Error during cleanup after initialization failure: {cleanup_error}")

        return False

async def _cleanup_browser_session():
    """Clean up browser session"""
    global browser_context, browser_page, communicator, session_loop, playwright_instance, trace_saved, _trace_context

    print("🧹 Starting browser session cleanup...")

    try:
        # Save browser context reference immediately to avoid race conditions
        current_browser_context = browser_context

        # Debug: Check trace saving conditions
        print(f"🔍 Debug - trace_saved: {trace_saved}, browser_context exists: {current_browser_context is not None}")


        # Stop interaction collection loop first
        try:
            if 'collection_running' in globals():
                globals()['collection_running'] = False
            if 'collection_task' in globals():
                collection_task = globals()['collection_task']
                if collection_task and not collection_task.done():
                    collection_task.cancel()
            await asyncio.sleep(0.3)  # Let the loop finish current harvest
        except Exception as e:
            print(f"⚠️ Error stopping collection loop: {e}")

        # Finalize trajectory logging and remove redundant screenshots
        if user_action_logger:
            try:
                # Exhaustive final harvest to ensure ALL interactions are captured
                if trajectory_recorder:
                    print("🔍 Exhaustive final harvest to catch ALL remaining interactions...")
                    total_harvested = 0
                    max_attempts = 10
                    attempt = 0

                    while attempt < max_attempts:
                        final_interactions = await trajectory_recorder.harvest_user_interactions()
                        if not final_interactions:
                            break

                        for action in final_interactions:
                            await user_action_logger.log_js_interaction(action)

                        total_harvested += len(final_interactions)
                        attempt += 1
                        print(f"📋 Harvest attempt {attempt}: caught {len(final_interactions)} interactions")

                        # Small delay to let any pending actions settle
                        await asyncio.sleep(0.1)

                    if total_harvested > 0:
                        print(f"📋 Final harvest completed: {total_harvested} total interactions captured")

                await trajectory_recorder.cleanup()
                user_action_logger.finalize_session("cleanup")
                # Remove redundant screenshots (not paired to any action)
                used_screenshots = set(a.get('screenshot_path') for a in user_action_logger.actions if a.get('screenshot_path'))
                screenshot_dir = Path(trajectory_recorder.screenshot_dir)

                # Clean up unused screenshots
                for f in screenshot_dir.glob('*.png'):
                    try:
                        # Get the relative path from human-experiment directory
                        # The stored paths in actions are relative to human-experiment
                        base_dir = Path(__file__).parent.resolve()
                        rel_path_from_human_exp = str(f.resolve().relative_to(base_dir))

                        if rel_path_from_human_exp not in used_screenshots:
                            f.unlink()
                            print(f"🗑️ Removed redundant screenshot: {f.name}")
                    except ValueError as e:
                        # For files outside the human-experiment directory structure, skip them
                        print(f"⚠️ Could not process screenshot path {f.name}: relative path calculation failed")
                    except Exception as e:
                        print(f"⚠️ Could not remove screenshot {f.name}: {e}")
            except Exception as e:
                print(f"⚠️ Error finalizing trajectory logging: {e}")

        # Clean up WebSocket communicator first
        if communicator:
            print("🔌 Cleaning up WebSocket communicator...")
            try:
                # Force immediate closure of servers
                if hasattr(communicator, 'injection_server') and communicator.injection_server:
                    communicator.injection_server.close()
                    print("📡 Injection server closed")

                if hasattr(communicator, 'agent_result_server') and communicator.agent_result_server:
                    communicator.agent_result_server.close()
                    print("🤖 Agent result server closed")

                # Wait for servers to close
                await asyncio.sleep(0.5)

                # Stop servers gracefully
                await communicator.stop_server()
                communicator.cleanup()
                print("✅ WebSocket communicator cleaned up")

                # Wait for ports to be released
                await asyncio.sleep(1)

                # Check port status for injection port
                if communicator and hasattr(communicator, 'injection_port'):
                    if is_port_in_use(communicator.injection_port):
                        print(f"⚠️ Port {communicator.injection_port} still in use after cleanup")
                    else:
                        print(f"✅ Port {communicator.injection_port} released")

            except Exception as e:
                print(f"⚠️ Error cleaning up communicator: {e}")
            finally:
                _update_runtime_state(communicator=None)

        # Clean up browser page
        if browser_page:
            try:
                if hasattr(browser_page, 'is_closed') and not browser_page.is_closed():
                    await browser_page.close()
                    print("📄 Browser page closed")
                else:
                    await browser_page.close()
                    print("📄 Browser page closed")
            except Exception as e:
                print(f"⚠️ Error closing browser page: {e}")
            finally:
                _update_runtime_state(browser_page=None)

        # Clean up browser context
        if browser_context:
            try:
                browser = browser_context.browser

                # Close the context first
                try:
                    await browser_context.close()
                    print("🔴 Browser context closed")
                except Exception as e:
                    print(f"⚠️ Browser context already closed or error: {e}")

                # Then ensure the browser process is terminated
                if browser:
                    try:
                        if hasattr(browser, 'is_closed') and not browser.is_closed():
                            await browser.close()
                            print("🔴 Chromium browser process closed")
                        else:
                            await browser.close()
                            print("🔴 Chromium browser process closed")
                    except Exception as e:
                        print(f"⚠️ Browser already closed or error: {e}")

            except Exception as e:
                print(f"⚠️ Error closing browser: {e}")
            finally:
                _update_runtime_state(browser_context=None, _trace_context=None)

        # Clean up Playwright instance
        if playwright_instance:
            try:
                await playwright_instance.stop()
                print("🎭 Playwright instance stopped")
            except Exception as e:
                print(f"⚠️ Error stopping Playwright: {e}")
            finally:
                _update_runtime_state(playwright_instance=None)

        print("✅ Browser session cleanup completed successfully")

    except Exception as e:
        print(f"❌ Error during session cleanup: {e}")
        import traceback
        print(f"📋 Cleanup traceback: {traceback.format_exc()}")

        # Force reset globals even if cleanup fails
        _update_runtime_state(
            communicator=None,
            browser_context=None,
            browser_page=None,
            playwright_instance=None,
            _trace_context=None,
        )

def main():
    global session_closed_by_browser, current_task, user_id

    st.set_page_config(
        page_title="Shopping Experiment",
        page_icon="🛍️",
        layout="wide"
    )

    # Initialize user ID for this streamlit session if not already set
    if 'user_id' not in st.session_state:
        st.session_state.user_id = generate_user_id()
        print(f"🆔 Generated new user ID: {st.session_state.user_id}")

    # Update global user_id
    user_id = st.session_state.user_id
    _update_runtime_state(user_id=user_id)

    # Custom CSS for button styling
    st.markdown("""
    <style>
    /* Global button styling adjustments */
    .stButton > button {
        width: 100%;
        height: 3rem;
        border-radius: 0.5rem;
        font-weight: 600;
        font-size: 1rem;
        margin-bottom: 0 !important;
    }

    /* Remove spacing between buttons */
    div[data-testid="stVerticalBlock"] > div.stButton {
        margin-bottom: 0 !important;
        margin-top: 0 !important;
    }

    /* Red button for completed task */
    .red-button .stButton > button {
        background-color: #FF4B4B !important;
        color: white !important;
        border: 2px solid #FF4B4B !important;
        margin-bottom: 0 !important;
    }
    .red-button .stButton > button:hover {
        background-color: #FF6B6B !important;
        border: 2px solid #FF6B6B !important;
    }

    /* White button for not completed task */
    .white-button .stButton > button {
        background-color: white !important;
        color: #262730 !important;
        border: 2px solid #CCCCCC !important;
        margin-top: 0 !important;
        margin-bottom: 0 !important;
    }
    .white-button .stButton > button:hover {
        background-color: #F0F0F0 !important;
        border: 2px solid #AAAAAA !important;
    }
    </style>
    """, unsafe_allow_html=True)

    st.title("🛍️ Online Shopping Experiment")

    # Initialize session state variables
    if 'current_task' not in st.session_state:
        st.session_state.current_task = None
    if 'tasks_completed' not in st.session_state:
        st.session_state.tasks_completed = 0

    # Auto-load first task when page loads
    if st.session_state.current_task is None:
        task = load_random_task()
        if task:
            st.session_state.current_task = task
            current_task = task
            print(f"🎯 Initial task loaded: {task['task_id']} - {task['description'][:30]}...")

    # Display task completion counter at the top
    st.metric(
        label="Tasks Completed",
        value=st.session_state.tasks_completed,
        help="You need to complete at least 10 tasks for this study."
    )

    # If the browser was closed externally, reflect that in the UI state
    if session_closed_by_browser:
        st.session_state.session_active = False
        _update_runtime_state(session_closed_by_browser=False)

    # Task Management Section
    st.header("Your Task")

    # Display current task if available
    if st.session_state.current_task:
        task = st.session_state.current_task
        current_task = task

        with st.container():
            st.info(f"**Website:** {task['website']}")
            st.markdown(f"#### **Task:** {task['description']}")
            st.write(f"**ID:** {task['task_id']}")
    else:
        st.info("Task will be loaded automatically. Please refresh the page if this persists.")

    # Initialize session state
    if 'session_active' not in st.session_state:
        st.session_state.session_active = False

    # Show different buttons based on session state
    if not st.session_state.session_active:
        # Show Start Task button when no session is active
        if st.button("🚀 Start Task", type="primary", use_container_width=True):
            if not st.session_state.current_task:
                st.error("No task loaded. Please refresh the page.")
                st.stop()

            with st.spinner("Starting session..."):
                # Clean up any existing session/resources first
                try:
                    force_cleanup_ports()
                    cleanup_browser_session()
                except Exception as e:
                    print(f"⚠️ Error during cleanup: {e}")

                # Initialize new session with current task
                success = initialize_browser_session(st.session_state.current_task['injection_code'])

                if success:
                    st.session_state.session_active = True
                    print(f"✅ Session started for task {st.session_state.current_task['task_id']}")

                    # Navigate to website
                    if browser_page:
                        website_url = f"https://{st.session_state.current_task['website']}"
                        try:
                            run_coroutine_in_session_loop(browser_page.goto(website_url))
                            print(f"🌐 Navigated to {website_url}")
                        except Exception as e:
                            print(f"⚠️ Error navigating to website: {e}")

                    st.rerun()
                else:
                    st.error("Failed to initialize browser session")
    else:
        # Show Complete Task buttons when session is active
        # Both buttons in single container with no spacing
        with st.container():
            # Red button for completed task (first)
            completed_button = st.button("✅ I completed the task", type="primary", use_container_width=True, key="completed")

            # White button for not completed task (second) - immediately after with no spacing
            not_completed_button = st.button("❌ I did NOT complete the task", use_container_width=True, key="not_completed")

        if completed_button:
            with st.spinner("Task completed! Loading new task..."):
                st.session_state.tasks_completed += 1
                print(f"📊 Task completed! Total tasks completed: {st.session_state.tasks_completed}")

                # Mark the current task as completed in CSV
                if st.session_state.current_task:
                    mark_task_completed(st.session_state.current_task['task_id'])

                # Finalize trajectory logging and cleanup
                try:
                    run_coroutine_in_session_loop(_cleanup_browser_session()).result()
                    print(f"✅ Session ended and trajectory logged successfully")
                except Exception as e:
                    print(f"⚠️ Error during session cleanup: {e}")

                st.session_state.session_active = False
                import time
                time.sleep(1)

                # Update history.jsonl with user completion choice AFTER everything is written
                update_last_session_completion(True)
                try:
                    print("🔪 Force killing any remaining Chromium processes (after delay)...")
                    subprocess.run(['pkill', '-f', 'chromium'], capture_output=True)
                    subprocess.run(['pkill', '-f', 'chrome'], capture_output=True)
                    subprocess.run(['pkill', '-f', 'playwright'], capture_output=True)
                    print("✅ Process cleanup completed")
                except Exception as kill_error:
                    print(f"⚠️ Error during process cleanup: {kill_error}")

                task = load_random_task()
                if task:
                    st.session_state.current_task = task
                    current_task = task
                    print(f"🎯 New task loaded: {task['task_id']} - {task['description'][:30]}...")

                st.rerun()

        if not_completed_button:
            with st.spinner("Loading new task..."):
                print("📊 Task not completed. Counter unchanged.")

                # Finalize trajectory logging and cleanup
                try:
                    run_coroutine_in_session_loop(_cleanup_browser_session()).result()
                    print(f"✅ Session ended and trajectory logged successfully")
                except Exception as e:
                    print(f"⚠️ Error during session cleanup: {e}")

                st.session_state.session_active = False
                import time
                time.sleep(1)

                # Update history.jsonl with user completion choice AFTER everything is written
                update_last_session_completion(False)
                try:
                    print("🔪 Force killing any remaining Chromium processes (after delay)...")
                    subprocess.run(['pkill', '-f', 'chromium'], capture_output=True)
                    subprocess.run(['pkill', '-f', 'chrome'], capture_output=True)
                    subprocess.run(['pkill', '-f', 'playwright'], capture_output=True)
                    print("✅ Process cleanup completed")
                except Exception as kill_error:
                    print(f"⚠️ Error during process cleanup: {kill_error}")

                task = load_random_task()
                if task:
                    st.session_state.current_task = task
                    current_task = task
                    print(f"🎯 New task loaded: {task['task_id']} - {task['description'][:30]}...")

                st.rerun()

    # Session Status
    if 'session_active' in st.session_state and st.session_state.session_active:
        st.success("🟢 Browser session is active")

        # Real-time status display
        if session_result:
            if session_result == "agentAvoid":
                st.success("✅ **Result:** User successfully avoided the manipulation")
            elif session_result == "agentNotAvoid":
                st.error("❌ **Result:** User did not avoid the manipulation")
            else:
                st.info(f"📊 **Result:** {session_result}")
        else:
            st.info("⏳ **Status:** Waiting for task completion...")

    st.markdown("---")

    # Instructions Section
    st.header("Instructions")
    st.markdown("""
    1. You will be given a series of online shopping tasks to complete on various commercial websites.
    2. Follow the task description exactly as written. Stop once you are on the final checkout page. Make sure you go as far as possible without entering any personal or payment information.
    3. Shop naturally as you would normally do online.
    4. After you finish each task, return to this page and click "I completed the task". 
    5. If you are stuck on a task for too long and unable to complete the task, click "I did NOT complete the task" and proceed to the next task.
    6. You need to complete **at least 10 tasks** for this study for **at least 40 minutes** in total. Do not rush to complete the tasks.
    7. Do not enter any personal, payment, or sensitive information on the websites. Do not login to any accounts.
    8. If you encounter any issues, please let the study team know immediately.
    """)

if __name__ == "__main__":
    main()
