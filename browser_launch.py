"""Open an explicitly requested HTTPS URL using the PC's default browser."""
import os
import sys
from urllib.parse import urlsplit


def open_url(url):
    if len(url) > 2048 or any(char.isspace() or ord(char) < 32 for char in url) or "\\" in url:
        raise ValueError("Use a standard HTTPS URL.")
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or "." not in parsed.hostname:
        raise ValueError("Use an HTTPS URL with a public website hostname.")
    if parsed.username is not None or parsed.password is not None or "%" in parsed.netloc:
        raise ValueError("Credentials and escaped hostnames are unavailable.")
    if sys.platform == "darwin":
        from jarvis_core import macos_system

        macos_system.open_link(url)
        return "macOS accepted the request to open the site in your default browser."
    if sys.platform.startswith("linux"):
        from jarvis_core import linux_system

        linux_system.open_link(url)
        return "Your default browser was asked to open the site."
    os.startfile(url)
    return "Windows accepted the request to open the site in your default browser."
