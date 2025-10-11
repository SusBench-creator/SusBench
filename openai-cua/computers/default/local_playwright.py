from pathlib import Path
from playwright.sync_api import Browser, Page
from ..shared.base_playwright import BasePlaywrightComputer


class LocalPlaywrightBrowser(BasePlaywrightComputer):
    """Launches a local Chromium instance using Playwright with extension support."""

    def __init__(self, headless: bool = False, enable_extension: bool = True, viewport: dict = None):
        super().__init__()
        self.headless = headless
        self.enable_extension = enable_extension
        self.custom_viewport = viewport

    def _get_browser_and_page(self) -> tuple[Browser, Page]:
        if self.custom_viewport:
            width, height = self.custom_viewport["width"], self.custom_viewport["height"]
        else:
            width, height = self.get_dimensions()
        
        if self.enable_extension:
            # Get the path to the browser extension (adjust path to be in parent directory)
            current_dir = Path(__file__).parent.parent.parent.parent
            extension_path = current_dir / "dark-pattern-browser-extension"
            
            # Ensure the extension path exists
            if not extension_path.exists():
                raise FileNotFoundError(f"Extension not found at {extension_path}")
            
            print(f"Loading extension from: {extension_path}")
            
            launch_args = [
                f"--window-size={width},{height}",
                f"--disable-extensions-except={extension_path}",
                f"--load-extension={extension_path}",
                "--disable-web-security",
                "--disable-blink-features=AutomationControlled",
                "--disable-features=VizDisplayCompositor",
                "--no-first-run",
                "--no-default-browser-check",
            ]
            
            # Launch browser with persistent context and extension loaded
            context = self._playwright.chromium.launch_persistent_context(
                user_data_dir=None,  # Use temporary profile
                headless=self.headless,
                viewport={"width": width, "height": height},
                args=launch_args,
                user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            )
            
            # Get the browser object from the context
            browser = context.browser
            
            # Create a page to work with
            page = context.new_page()
            
        else:
            # Original implementation without extension
            launch_args = [
                f"--window-size={width},{height}",
                "--disable-extensions",
                "--disable-file-system",
            ]
            browser = self._playwright.chromium.launch(
                chromium_sandbox=True,
                headless=self.headless,
                args=launch_args,
                env={"DISPLAY": ":0"},
            )

            context = browser.new_context()
            page = context.new_page()
            page.set_viewport_size({"width": width, "height": height})

        # Add event listeners for page creation and closure
        if hasattr(context, 'on'):
            context.on("page", self._handle_new_page)
        
        page.on("close", self._handle_page_close)

        return browser, page

    def _handle_new_page(self, page: Page):
        """Handle the creation of a new page."""
        print("New page created")
        self._page = page
        page.on("close", self._handle_page_close)

    def _handle_page_close(self, page: Page):
        """Handle the closure of a page."""
        try:
            if self._page == page and self._browser and self._browser.contexts:
                if self._browser.contexts[0].pages:
                    self._page = self._browser.contexts[0].pages[-1]
                else:
                    self._page = None
        except Exception:
            # Silently ignore errors during cleanup
            pass
