"""Claude through the Anthropic API (API key).

  - the system prompt is cached (cache_control): the big feature catalog is billed at the
    cache-read rate after the first request and answers come faster;
  - the answer is constrained to the JSON schema (structured outputs);
  - on a policy decline the request can be retried on a fallback model server-side.
"""
from __future__ import annotations

import json

from .base import Provider, ProviderError, Usage, image_list, parse_json

ALIASES = {"sonnet": "claude-sonnet-5-5", "opus": "claude-opus-5-5", "haiku": "claude-haiku-5-5"}
# models that accept the server-side fallback parameter
FALLBACK_MODELS = ("claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5")
FALLBACK_BETA = "server-side-fallback-2026-07-01"


def thinking_off(model: str) -> dict | None:
    """The 'thinking off' setting differs per model; None = cannot be turned off (omit the field)."""
    if model.startswith("claude-sonnet-5-5"):
        return {"type": "between_tools"}
    if model.startswith(("claude-opus-5-5", "claude-fable", "claude-mythos")):
        return None  # thinking is always on: lower the effort instead
    return {"type": "disabled"}


class AnthropicProvider(Provider):
    def __init__(self, *args, client=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.model = ALIASES.get(self.stage.model, self.stage.model)
        if client is None:
            try:
                import anthropic
            except ImportError:
                raise ProviderError("the 'anthropic' package is not installed: pip install -e \".[anthropic]\"") from None
            key = self.profile.api_key()
            client = anthropic.AsyncAnthropic(api_key=key) if key else anthropic.AsyncAnthropic()
        self.client = client

    def request(self, image_b64: str | list[str], text: str) -> dict:
        output_config: dict = {"format": {"type": "json_schema", "schema": self.schema}}
        if self.stage.effort:
            output_config["effort"] = self.stage.effort
        req = {
            "model": self.model,
            "max_tokens": self.stage.max_tokens,
            "system": [{"type": "text", "text": self.system, "cache_control": {"type": "ephemeral"}}],
            "messages": [{"role": "user", "content": [
                *({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": b}}
                  for b in image_list(image_b64)),
                {"type": "text", "text": text},
            ]}],
            "output_config": output_config,
        }
        if self.stage.thinking == "off":
            t = thinking_off(self.model)
            if t:
                req["thinking"] = t
        return req

    async def _ask(self, image_b64: str | list[str], text: str) -> tuple[dict, Usage]:
        req = self.request(image_b64, text)
        try:
            if self.profile.fallbacks and self.model.startswith(FALLBACK_MODELS):
                resp = await self.client.beta.messages.create(betas=[FALLBACK_BETA], fallbacks="default", **req)
            else:
                resp = await self.client.messages.create(**req)
        except Exception as e:
            if type(e).__module__.startswith("anthropic"):  # API, network, auth, rate-limit errors
                raise ProviderError(f"Anthropic API: {e}") from e
            raise
        if resp.stop_reason == "refusal":
            raise ProviderError(f"the model declined the request ({getattr(resp, 'stop_details', None)})")
        if resp.stop_reason == "max_tokens":
            raise ProviderError("the answer hit max_tokens; raise max_tokens for this stage")
        text_out = next((b.text for b in resp.content if b.type == "text"), None)
        u = resp.usage
        usage = Usage(
            input_tokens=u.input_tokens or 0,
            output_tokens=u.output_tokens or 0,
            cache_read_tokens=getattr(u, "cache_read_input_tokens", 0) or 0,
            cache_write_tokens=getattr(u, "cache_creation_input_tokens", 0) or 0,
            calls=1,
        )
        try:
            return parse_json(text_out, self.schema), usage
        except json.JSONDecodeError as e:
            raise ValueError(str(e)) from e

    async def close(self) -> None:
        close = getattr(self.client, "close", None)
        if close:
            await close()
