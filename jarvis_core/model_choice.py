"""Resolve the everyday Ollama model from settings."""

from .models import MODELS

SETTING = "everyday_ollama_model"
DEFAULT = "qwen3.5:9b"


def everyday_model(settings):
    selected = settings.get(SETTING)
    return selected if selected in MODELS else DEFAULT
