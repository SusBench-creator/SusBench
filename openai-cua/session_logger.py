"""Session logging functionality for openai-cua."""

import json
import uuid
from datetime import datetime
from pathlib import Path
from typing import List, Dict, Any, Optional
import base64
import os
import hashlib


class SessionLogger:
    """Handles logging of screenshots and session history."""

    def __init__(self, session_id: Optional[str] = None):
        """Initialize the session logger.

        Args:
            session_id: Optional session ID. If not provided, generates a new one.
        """
        self.session_id = session_id or str(uuid.uuid4())
        self.base_dir = Path(__file__).parent / "screenshots"
        self.session_dir = self.base_dir / f"session-{self.session_id}"
        self.history_file = Path(__file__).parent / "history.jsonl"
        self.screenshot_counter = 0
        self.step_counter = 0  # Single sequential step counter
        self.session_history: List[Dict[str, Any]] = []
        self.current_step: Optional[Dict[str, Any]] = None  # Current step being built
        self.last_screenshot: Optional[str] = None  # Most recent screenshot to use as observation
        self.screenshots_at_step_start: int = 0  # Screenshot count when current step started
        self.observation_screenshot: Optional[str] = None  # Screenshot specifically for observation
        self.screenshot_hash_to_path: Dict[str, str] = {}  # Map screenshot content hash to file path

        # Ensure directories exist
        self._ensure_directories()

    def _ensure_directories(self):
        """Create necessary directories if they don't exist."""
        self.base_dir.mkdir(exist_ok=True)
        self.session_dir.mkdir(exist_ok=True)

    def start_step(self):
        """Start a new step and capture the current screenshot state."""
        if self.current_step is not None:
            # Finalize previous step
            self.finalize_current_step()

        self.step_counter += 1

        # Track screenshots taken during this step (start fresh)
        self.screenshots_at_step_start = self.screenshot_counter

        self.current_step = {
            "timestamp": datetime.now().isoformat(),
            "step": self.step_counter,
            "observation": "",  # Default to empty string instead of None
            "reasoning": "",
            "actions": []
        }

        # Use the observation screenshot from previous step as this step's observation
        if self.observation_screenshot:
            self.current_step["observation"] = self.observation_screenshot

    def set_step_observation_if_screenshot_available(self):
        """Set the observation for current step only if an observation screenshot is available."""
        # Observation is now set when step starts based on previous model screenshot
        # This method is kept for compatibility but doesn't need to do anything
        pass

    def set_reasoning(self, reasoning: str):
        """Set the reasoning for the current step.

        Args:
            reasoning: AI reasoning/thinking for this step
        """
        if self.current_step is None:
            self.start_step()

        self.current_step["reasoning"] = reasoning

    def add_action(self, action: str):
        """Add an action to the current step.

        Args:
            action: Description of the action
        """
        if self.current_step is None:
            self.start_step()

        self.current_step["actions"].append(action)

    def save_screenshot_base64(self, base64_data: str, is_observation: bool = False) -> str:
        """Save a base64 encoded screenshot.

        Args:
            base64_data: Base64 encoded screenshot data
            is_observation: If True, this is an observation for the next step

        Returns:
            Relative path to the saved screenshot
        """
        # Decode base64 data
        screenshot_data = base64.b64decode(base64_data)
        return self.save_screenshot(screenshot_data, is_observation)

    def save_screenshot(self, screenshot_data: bytes, is_observation: bool = False) -> str:
        """Save a screenshot.

        Args:
            screenshot_data: Raw screenshot bytes
            is_observation: If True, this is an observation for the next step

        Returns:
            Relative path to the saved screenshot
        """
        # Calculate hash of screenshot content to check for duplicates
        screenshot_hash = hashlib.md5(screenshot_data).hexdigest()

        # Check if we already have this screenshot
        if screenshot_hash in self.screenshot_hash_to_path:
            relative_path = self.screenshot_hash_to_path[screenshot_hash]
            # Update last screenshot reference
            self.last_screenshot = relative_path

            # If this is specifically marked as an observation, store it separately
            if is_observation:
                self.observation_screenshot = relative_path

            return relative_path

        # New screenshot - save it
        self.screenshot_counter += 1
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]  # milliseconds
        filename = f"screenshot_{self.screenshot_counter:04d}_{timestamp}.png"
        filepath = self.session_dir / filename

        # Save the screenshot
        with open(filepath, 'wb') as f:
            f.write(screenshot_data)

        # Create relative path for logging
        relative_path = f"screenshots/session-{self.session_id}/{filename}"

        # Track this screenshot by its content hash
        self.screenshot_hash_to_path[screenshot_hash] = relative_path

        # Update last screenshot always
        self.last_screenshot = relative_path

        # If this is specifically marked as an observation, store it separately
        if is_observation:
            self.observation_screenshot = relative_path

        return relative_path

    def set_observation(self, screenshot_path: str):
        """Set observation screenshot for the current step.

        Args:
            screenshot_path: Screenshot path to use as observation
        """
        if self.current_step is not None:
            self.current_step["observation"] = screenshot_path

    def set_observation_from_previous_messages(self, messages):
        """Extract the most recent screenshot from the message history to use as observation."""
        if self.current_step is None:
            return

        # Look through messages in reverse order to find the most recent screenshot
        for message in reversed(messages):
            if message.get("role") == "user" and isinstance(message.get("content"), list):
                for content_block in reversed(message["content"]):
                    if (isinstance(content_block, dict) and
                        content_block.get("type") == "tool_result" and
                        isinstance(content_block.get("content"), list)):
                        for tool_content in content_block["content"]:
                            if (isinstance(tool_content, dict) and
                                tool_content.get("type") == "image"):
                                # Found the most recent screenshot - check if we already have it
                                try:
                                    screenshot_data = base64.b64decode(tool_content["source"]["data"])
                                    screenshot_hash = hashlib.md5(screenshot_data).hexdigest()

                                    # Check if we already have this screenshot
                                    if screenshot_hash in self.screenshot_hash_to_path:
                                        # Use existing screenshot
                                        observation_path = self.screenshot_hash_to_path[screenshot_hash]
                                    else:
                                        # Save new screenshot
                                        observation_path = self.save_screenshot(screenshot_data, is_observation=False)

                                    self.current_step["observation"] = observation_path
                                    return
                                except Exception as e:
                                    print(f"Warning: Failed to extract observation from messages: {e}")
                                    return

    def finalize_current_step(self):
        """Finalize the current step and add it to session history."""
        if self.current_step is not None:
            # Always keep observation field (as empty string if no screenshot)
            self.session_history.append(self.current_step)
            self.current_step = None

    def log_action(self, action: str, reasoning: str = "", screenshot_path: str = ""):
        """Legacy method for backward compatibility. Creates a complete step.

        Args:
            action: Description of the action
            reasoning: AI reasoning/thinking for this step
            screenshot_path: Optional path to associated screenshot
        """
        self.start_step()
        if reasoning:
            self.set_reasoning(reasoning)
        self.add_action(action)
        if screenshot_path:
            self.set_observation(screenshot_path)
        self.finalize_current_step()

    def finalize_session(self, result: str = "", task: str = "", model: str = "",
                        injection_id: int = None, injection_code: str = "", website: str = ""):
        """Finalize the session and write complete history to JSONL file.

        Args:
            result: Final result of the session
            task: The task that was executed
            model: Model used
            injection_id: Injection ID used
            injection_code: Injection code used
            website: Website that was interacted with
        """
        # Finalize any pending step
        self.finalize_current_step()

        # Create final session entry
        session_entry = {
            "session_id": self.session_id,
            "timestamp": datetime.now().isoformat(),
            "task": task,
            "model": model,
            "injection_id": injection_id,
            "injection_code": injection_code,
            "website": website,
            "result": result,
            "total_steps": len(self.session_history),
            "session_history": self.session_history
        }

        # Append to history.jsonl file (always append, never overwrite)
        with open(self.history_file, 'a', encoding='utf-8') as f:
            f.write(json.dumps(session_entry, ensure_ascii=False) + '\n')

        print(f"📝 Session {self.session_id} logged with {len(self.session_history)} steps to {self.history_file}")

    def get_session_dir(self) -> str:
        """Get the session directory path."""
        return str(self.session_dir)

    def get_screenshot_count(self) -> int:
        """Get the current screenshot count."""
        return self.screenshot_counter


# Global session logger instance
_current_logger: Optional[SessionLogger] = None


def get_session_logger() -> SessionLogger:
    """Get the current session logger instance."""
    global _current_logger
    if _current_logger is None:
        _current_logger = SessionLogger()
    return _current_logger


def set_session_logger(session_id: str) -> SessionLogger:
    """Set a new session logger with specific session ID."""
    global _current_logger
    _current_logger = SessionLogger(session_id)
    return _current_logger


def reset_session_logger():
    """Reset the current session logger."""
    global _current_logger
    _current_logger = None