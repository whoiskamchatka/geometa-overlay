"""Claude through Claude Code (Claude Agent SDK): runs on the user's Claude subscription, no API key.

Speed tricks:
  - a Claude Code process is started in advance (before the hotkey is pressed);
  - own short system prompt, no Claude Code tools, no settings files;
  - the image goes straight into the message, the answer is plain JSON in ONE model turn
    (Claude Code's structured output costs an extra turn);
  - every request gets a fresh client (no earlier screenshots in context), the next one
    warms up in the background.
"""
from __future__ import annotations

import asyncio
import hashlib

from claude_agent_sdk import ClaudeAgentOptions, ClaudeSDKClient, ResultMessage

from .base import Provider, ProviderError, Usage, image_list, json_instruction, parse_json

# A long system prompt does not fit into the Windows command line: pass it as a file.
FILE_PROMPT_OVER = 6000
# effort -> thinking budget in tokens (low: no forced thinking)
THINKING_BUDGET = {"medium": 2000, "high": 8000}


class ClaudeCodeProvider(Provider):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        prompt = self.system + json_instruction(self.schema)
        if len(prompt) > FILE_PROMPT_OVER:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            digest = hashlib.sha1(prompt.encode("utf-8")).hexdigest()[:12]
            path = self.cache_dir / f"system_prompt_{digest}.md"
            if not path.exists():
                path.write_text(prompt, encoding="utf-8")
            system_prompt = {"type": "file", "path": str(path)}
        else:
            system_prompt = prompt
        kw = {"effort": self.stage.effort} if self.stage.effort else {}
        budget = THINKING_BUDGET.get(self.stage.effort or "")
        if budget and self.stage.thinking != "off":
            # effort alone lets the model skip thinking on a picture; a budget makes it think
            kw["thinking"] = {"type": "enabled", "budget_tokens": budget}
        self.options = ClaudeAgentOptions(system_prompt=system_prompt, tools=[], setting_sources=[],
                                          model=self.stage.model, **kw)
        self._spare: asyncio.Task | None = None

    async def _new_client(self) -> ClaudeSDKClient:
        client = ClaudeSDKClient(self.options)
        await client.connect()
        return client

    def prewarm(self) -> None:
        if self._spare is None:
            self._spare = asyncio.create_task(self._new_client())

    async def _ask(self, image_b64: str | list[str], text: str) -> tuple[dict, Usage]:
        self.prewarm()
        task, self._spare = self._spare, None
        client = await task
        self.prewarm()  # the next client warms up while this request runs

        async def msg():
            yield {
                "type": "user",
                "message": {"role": "user", "content": [
                    *({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": b}}
                      for b in image_list(image_b64)),
                    {"type": "text", "text": text},
                ]},
                "parent_tool_use_id": None,
            }

        try:
            await client.query(msg())
            result = None
            async for m in client.receive_response():
                if isinstance(m, ResultMessage):
                    result = m
        finally:
            asyncio.create_task(client.disconnect())
        if result is None or result.is_error:
            raise ProviderError(f"Claude Code request failed: {result and (result.subtype, result.errors, result.result)}")
        u = result.usage or {}
        usage = Usage(
            input_tokens=int(u.get("input_tokens") or 0),
            output_tokens=int(u.get("output_tokens") or 0),
            cache_read_tokens=int(u.get("cache_read_input_tokens") or 0),
            cache_write_tokens=int(u.get("cache_creation_input_tokens") or 0),
            cost_usd=result.total_cost_usd,  # API-equivalent estimate; a subscription is not billed per call
            calls=1,
        )
        return parse_json(result.result, self.schema), usage

    async def close(self) -> None:
        if self._spare:
            task, self._spare = self._spare, None
            try:
                await (await task).disconnect()
            except Exception:
                pass
