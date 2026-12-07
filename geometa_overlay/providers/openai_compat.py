"""Any OpenAI-compatible chat API: OpenAI, OpenRouter, Gemini, Groq, Ollama, LM Studio, vLLM...

The model must accept images. JSON is requested three ways, set per provider profile:
  json_schema — the server enforces the schema (OpenAI, some others);
  json_object — the server guarantees a JSON object; the schema goes into the prompt;
  none        — only the prompt asks for JSON (servers without JSON mode).
"""
from __future__ import annotations

import json

from .base import Provider, ProviderError, Usage, image_list, json_instruction, parse_json


class OpenAICompatProvider(Provider):
    def __init__(self, *args, client=None, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.profile.base_url:
            raise ProviderError(f"provider '{self.profile.name}' has no base_url")
        if client is None:
            try:
                from openai import AsyncOpenAI
            except ImportError:
                raise ProviderError("the 'openai' package is not installed: pip install -e \".[openai]\"") from None
            key = self.profile.api_key()
            if self.profile.api_key_env and not key:
                raise ProviderError(f"set the {self.profile.api_key_env} environment variable (or put it in .env) "
                                    f"to use the '{self.profile.name}' provider")
            client = AsyncOpenAI(base_url=self.profile.base_url, api_key=key or "not-needed")
        self.client = client
        fmt = self.profile.response_format
        self.system_text = self.system if fmt == "json_schema" else self.system + json_instruction(self.schema)

    def request(self, image_b64: str | list[str], text: str) -> dict:
        req = {
            "model": self.stage.model,
            "messages": [
                {"role": "system", "content": self.system_text},
                {"role": "user", "content": [
                    {"type": "text", "text": text},
                    *({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b}"}}
                      for b in image_list(image_b64)),
                ]},
            ],
            self.profile.max_tokens_param: self.stage.max_tokens,
        }
        fmt = self.profile.response_format
        if fmt == "json_schema":
            req["response_format"] = {"type": "json_schema",
                                      "json_schema": {"name": "answer", "schema": self.schema, "strict": True}}
        elif fmt == "json_object":
            req["response_format"] = {"type": "json_object"}
        if self.profile.send_effort and self.stage.effort:
            req["reasoning_effort"] = self.stage.effort
        return req

    async def _ask(self, image_b64: str | list[str], text: str) -> tuple[dict, Usage]:
        try:
            resp = await self.client.chat.completions.create(**self.request(image_b64, text))
        except Exception as e:
            if type(e).__module__.startswith("openai"):
                raise ProviderError(f"{self.profile.name}: {e}") from e
            raise
        if not resp.choices:
            raise ProviderError(f"{self.profile.name}: empty answer")
        choice = resp.choices[0]
        if choice.finish_reason == "length":
            raise ProviderError("the answer hit max_tokens; raise max_tokens for this stage")
        u = resp.usage
        details = getattr(u, "prompt_tokens_details", None) if u else None
        cached = (getattr(details, "cached_tokens", 0) or 0) if details else 0
        usage = Usage(
            input_tokens=((u.prompt_tokens or 0) - cached) if u else 0,
            output_tokens=(u.completion_tokens or 0) if u else 0,
            cache_read_tokens=cached,
            calls=1,
        )
        try:
            return parse_json(choice.message.content, self.schema), usage
        except json.JSONDecodeError as e:
            raise ValueError(str(e)) from e

    async def close(self) -> None:
        close = getattr(self.client, "close", None)
        if close:
            await close()
