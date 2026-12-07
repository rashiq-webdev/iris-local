"""The product name used by the Help Center content, in one place.

Help articles refer to the product with the placeholders {product}, {assistant} and {legacy}; the loader fills them in
from these constants, so a later rename touches this file only. Existing code and screens are not renamed by this
module: it only feeds the new help strings.
"""

from jarvis_core import branding

# Re-exported from the central constants. Articles say {product}; the owner wants the short name "Iris" in user-facing
# text, so {product} is the assistant name and FORMAL_NAME ("IRIS Local") is for About and store text only.
PRODUCT_NAME = branding.ASSISTANT_NAME
ASSISTANT_NAME = branding.ASSISTANT_NAME
LEGACY_NAME = branding.LEGACY_NAME
FORMAL_NAME = branding.PRODUCT_NAME
PRIMARY_COLOR = "#22D3EE"  # IRIS Obsidian Cyan primary

def fill(text):
    """Fill {product}, {assistant} and {legacy} in a string (used for the strings in help_errors/help_troubleshoot)."""
    for name, value in PLACEHOLDERS.items():
        text = text.replace("{" + name + "}", value)
    return text


PLACEHOLDERS = {
    "product": PRODUCT_NAME,
    "assistant": ASSISTANT_NAME,
    "legacy": LEGACY_NAME,
}
