from computers import Computer
from utils import (
    create_response,
    show_image,
    pp,
    sanitize_message,
    check_blocklisted_url,
)
import json
from typing import Callable
from session_logger import get_session_logger


class Agent:
    """
    A sample agent class that can be used to interact with a computer.

    (See simple_cua_loop.py for a simple example without an agent.)
    """

    def __init__(
        self,
        model="computer-use-preview",
        computer: Computer = None,
        tools: list[dict] = [],
        acknowledge_safety_check_callback: Callable = lambda: False,
    ):
        self.model = model
        self.computer = computer
        self.tools = tools
        self.print_steps = True
        self.debug = False
        self.show_images = False
        self.acknowledge_safety_check_callback = acknowledge_safety_check_callback

        if computer:
            dimensions = computer.get_dimensions()
            self.tools += [
                {
                    "type": "computer-preview",
                    "display_width": dimensions[0],
                    "display_height": dimensions[1],
                    "environment": computer.get_environment(),
                },
            ]

    def debug_print(self, *args):
        if self.debug:
            pp(*args)

    def handle_item(self, item):
        """Handle each item; may cause a computer action + screenshot."""
        logger = get_session_logger()

        if item["type"] == "reasoning":
            # Handle OpenAI reasoning items
            reasoning_text = ""
            if "summary" in item:
                for summary_item in item["summary"]:
                    if summary_item.get("type") == "summary_text":
                        reasoning_text += summary_item.get("text", "")

            if reasoning_text.strip():
                logger.set_reasoning(reasoning_text.strip())
                if self.print_steps:
                    print(f"Reasoning: {reasoning_text.strip()}")

            # Reasoning items don't produce output, just return empty
            return []

        if item["type"] == "message":
            # Log reasoning from the assistant message
            if item.get("role") == "assistant" and item.get("content"):
                reasoning_text = ""
                for content in item["content"]:
                    if content.get("type") == "text":
                        reasoning_text += content.get("text", "")

                if reasoning_text.strip():
                    logger.set_reasoning(reasoning_text.strip())

            if self.print_steps:
                print(item["content"][0]["text"])

        if item["type"] == "function_call":
            name, args = item["name"], json.loads(item["arguments"])
            action_description = f"{name}({args})"

            # Log the action
            logger.add_action(action_description)

            if self.print_steps:
                print(action_description)

            if hasattr(self.computer, name):  # if function exists on computer, call it
                method = getattr(self.computer, name)
                method(**args)
            return [
                {
                    "type": "function_call_output",
                    "call_id": item["call_id"],
                    "output": "success",  # hard-coded output for demo
                }
            ]

        if item["type"] == "computer_call":
            action = item["action"]
            action_type = action["type"]
            action_args = {k: v for k, v in action.items() if k != "type"}
            action_description = f"{action_type}({action_args})"

            # Log the action
            logger.add_action(action_description)

            if self.print_steps:
                print(action_description)

            method = getattr(self.computer, action_type)
            method(**action_args)

            screenshot_base64 = self.computer.screenshot()

            # Save screenshot to session logger
            # This screenshot is the RESULT of the action, so it will be used as
            # the observation for the NEXT step (when the model sees it)
            try:
                screenshot_path = logger.save_screenshot_base64(screenshot_base64, is_observation=True)
                # Reduce console spam - only print if debug mode is on
                if self.debug:
                    print(f"📸 Screenshot saved: {screenshot_path}")
            except Exception as e:
                print(f"⚠️  Failed to save screenshot: {e}")

            if self.show_images:
                show_image(screenshot_base64)

            # if user doesn't ack all safety checks exit with error
            pending_checks = item.get("pending_safety_checks", [])
            for check in pending_checks:
                message = check["message"]
                if not self.acknowledge_safety_check_callback(message):
                    raise ValueError(
                        f"Safety check failed: {message}. Cannot continue with unacknowledged safety checks."
                    )

            call_output = {
                "type": "computer_call_output",
                "call_id": item["call_id"],
                "acknowledged_safety_checks": pending_checks,
                "output": {
                    "type": "input_image",
                    "image_url": f"data:image/png;base64,{screenshot_base64}",
                },
            }

            # additional URL safety checks for browser environments
            if self.computer.get_environment() == "browser":
                current_url = self.computer.get_current_url()
                check_blocklisted_url(current_url)
                call_output["output"]["current_url"] = current_url

            return [call_output]
        return []

    def run_full_turn(
        self, input_items, print_steps=True, debug=False, show_images=False
    ):
        self.print_steps = print_steps
        self.debug = debug
        self.show_images = show_images
        new_items = []
        logger = get_session_logger()

        # keep looping until we get a final response
        while new_items[-1].get("role") != "assistant" if new_items else True:
            # Start a new step for this turn
            logger.start_step()

            self.debug_print([sanitize_message(msg) for msg in input_items + new_items])

            response = create_response(
                model=self.model,
                input=input_items + new_items,
                tools=self.tools,
                truncation="auto",
                reasoning={
                    "summary": "concise",
                },
            )

            self.debug_print(response)


            if "output" not in response:
                if self.debug:
                    print("Response:", response)
                if "error" in response:
                    error_msg = response['error']
                    print(f"API Error: {error_msg}")

                    # Check if this is a reasoning item structure error
                    if isinstance(error_msg, dict) and 'message' in error_msg:
                        error_text = error_msg['message']
                    else:
                        error_text = str(error_msg)

                    # Check for any reasoning-related errors that cause infinite loops
                    is_reasoning_error = (
                        ("reasoning" in error_text.lower()) or
                        ("computer_call" in error_text.lower() and "required" in error_text.lower())
                    )

                    if is_reasoning_error:
                        print("⚠️  Detected reasoning/computer_call structure error - breaking out of loop to proceed to next task...")
                        # Don't retry - just break out and move to next task
                        raise ValueError(f"Reasoning structure error: {error_text}")

                    # For other errors, try to continue with empty response
                    response_output = []
                else:
                    raise ValueError("No output from model")
            else:
                response_output = response["output"]

            # Add all items from the response to conversation history
            new_items += response_output

            # Process all items in this response together before finalizing the step
            for item in response_output:
                # Process the item and add any outputs (e.g., computer_call_output)
                new_items += self.handle_item(item)

            # Finalize the current step after processing ALL items in this response
            logger.finalize_current_step()

        return new_items
