"""Common interface: one stage = one system prompt + one JSON schema; ask(image, text) -> dict."""
from __future__ import annotations

import json
from abc import ABC, abstractmethod
from dataclasses import dataclass, fields
from pathlib import Path

from ..settings import ProviderProfile, StageSettings


class ProviderError(RuntimeError):
    pass


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cost_usd: float | None = None  # only when the provider reports it
    calls: int = 0

    def __add__(self, other: "Usage") -> "Usage":
        cost = None if self.cost_usd is None and other.cost_usd is None else (self.cost_usd or 0) + (other.cost_usd or 0)
        return Usage(
            input_tokens=self.input_tokens + other.input_tokens,
            output_tokens=self.output_tokens + other.output_tokens,
            cache_read_tokens=self.cache_read_tokens + other.cache_read_tokens,
            cache_write_tokens=self.cache_write_tokens + other.cache_write_tokens,
            cost_usd=cost,
            calls=self.calls + other.calls,
        )

    @property
    def total_input(self) -> int:
        return self.input_tokens + self.cache_read_tokens + self.cache_write_tokens

    def as_dict(self) -> dict:
        return {f.name: getattr(self, f.name) for f in fields(self)}


def image_list(images: str | list[str]) -> list[str]:
    """One base64 JPEG or several -> a list (several are sent in one message, in this order)."""
    return [images] if isinstance(images, str) else list(images)


def json_instruction(schema: dict) -> str:
    """Appended to a system prompt when the provider cannot enforce the schema itself."""
    return ("\n\n# Output format\nReply with ONLY one JSON object — no prose, no code fences — "
            "that matches this JSON schema:\n" + json.dumps(schema, separators=(",", ":")))


def parse_json(text: str | None, schema: dict) -> dict:
    """Takes the outermost {...} from the reply and checks the required top-level keys."""
    if not text or "{" not in text:
        raise ValueError("no JSON in the reply")
    data = json.loads(text[text.index("{"): text.rindex("}") + 1])
    if not isinstance(data, dict):
        raise ValueError("the reply is not a JSON object")
    missing = [k for k in schema.get("required", []) if k not in data]
    if missing:
        raise ValueError(f"JSON is missing {missing}")
    return data


class Provider(ABC):
    """One model stage. Created once; ask() is called for every screenshot."""

    def __init__(self, stage: StageSettings, profile: ProviderProfile, system: str, schema: dict,
                 cache_dir: Path):
        self.stage = stage
        self.profile = profile
        self.system = system
        self.schema = schema  # plain JSON schema (an object schema)
        self.cache_dir = cache_dir

    def prewarm(self) -> None:
        """Called from the running event loop before the first request (optional)."""

    async def ask(self, image_b64: str | list[str], text: str) -> tuple[dict, Usage]:
        """image_b64: one base64 JPEG, or a list of them sent together in one message."""
        try:
            return await self._ask(image_b64, text)
        except ValueError as e:  # broken JSON (rare) — one retry
            print(f"! bad JSON from {self.profile.name}/{self.stage.model} ({e}), retrying")
            return await self._ask(image_b64, text)

    @abstractmethod
    async def _ask(self, image_b64: str | list[str], text: str) -> tuple[dict, Usage]:
        """Must raise ValueError for an unparsable answer and ProviderError for other failures."""

    async def close(self) -> None:
        pass

    @property
    def label(self) -> str:
        return f"{self.profile.name}:{self.stage.model}"
