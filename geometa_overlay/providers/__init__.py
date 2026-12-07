"""Model providers. make_provider() picks the implementation from the provider profile type."""
from __future__ import annotations

from pathlib import Path

from ..settings import ProviderProfile, StageSettings
from .base import Provider, ProviderError, Usage, json_instruction, parse_json

__all__ = ["Provider", "ProviderError", "Usage", "json_instruction", "parse_json", "make_provider"]


def make_provider(stage: StageSettings, profile: ProviderProfile, system: str, schema: dict,
                  cache_dir: Path) -> Provider:
    if profile.type == "claude_code":
        from .claude_code import ClaudeCodeProvider as cls
    elif profile.type == "anthropic":
        from .anthropic_api import AnthropicProvider as cls
    elif profile.type == "openai_compat":
        from .openai_compat import OpenAICompatProvider as cls
    else:  # validated in settings
        raise ProviderError(f"unknown provider type {profile.type!r}")
    return cls(stage, profile, system, schema, cache_dir)
