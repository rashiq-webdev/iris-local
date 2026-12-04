"""Resolve the everyday Ollama model from settings."""

from . import community_catalog, model_import
from .models import MODELS

SETTING = "everyday_ollama_model"
# An experimental community model, chosen by the user on purpose (never by onboarding or a recommendation).
COMMUNITY_SETTING = "community_ollama_model"
DEFAULT = "qwen3.5:9b"


def _runnable_import(tag):
    item = model_import.by_tag(tag)
    return item is not None and item["kind"] in ("gguf", "ollama")  # a custom endpoint cannot be the everyday model


def everyday_model(settings):
    community = settings.get(COMMUNITY_SETTING)
    if isinstance(community, str) and (community_catalog.by_tag(community) is not None or _runnable_import(community)):
        return community
    selected = settings.get(SETTING)
    return selected if selected in MODELS else DEFAULT
