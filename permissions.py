"""Authorize sensitive actions from a trusted user interface."""
import sys
from jarvis_core.branding import ASSISTANT_NAME


SCREEN_REQUESTS = {"what is on my screen", "describe my screen", "analyze my screen"}


def screen_requested(prompt):
    return prompt.strip(" ?.!").casefold() in SCREEN_REQUESTS


def require_action(action, *, read_only, paused):
    if paused:
        raise RuntimeError(f"{ASSISTANT_NAME} is paused.")
    if read_only:
        raise RuntimeError(f"{action} requires a typed request in assistant mode.")


def confirm_screen(prompt, confirmed_prompt):
    if confirmed_prompt == prompt:
        return
    if not sys.stdin.isatty() or input("Capture this screen for local analysis? Type YES to confirm. ").strip() != "YES":
        raise RuntimeError("Screen capture requires confirmation in the dashboard or an interactive terminal.")
