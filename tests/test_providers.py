import asyncio
from types import SimpleNamespace as NS

import pytest

from geometa_overlay.providers import ProviderError, Usage, parse_json
from geometa_overlay.providers.anthropic_api import AnthropicProvider, thinking_off
from geometa_overlay.providers.openai_compat import OpenAICompatProvider
from geometa_overlay.settings import BUILTIN_PROVIDERS, ProviderProfile, StageSettings

SCHEMA = {"type": "object", "properties": {"a": {"type": "integer"}}, "required": ["a"], "additionalProperties": False}


def profile(name):
    return ProviderProfile(name=name, **BUILTIN_PROVIDERS[name])


def test_parse_json():
    assert parse_json('Sure! {"a": 1} done', SCHEMA) == {"a": 1}
    with pytest.raises(ValueError):
        parse_json("no json here", SCHEMA)
    with pytest.raises(ValueError, match="missing"):
        parse_json('{"b": 2}', SCHEMA)


def test_usage_add():
    u = Usage(10, 2, 5, 1, None, 1) + Usage(1, 1, 0, 0, 0.5, 1)
    assert (u.input_tokens, u.output_tokens, u.cache_read_tokens, u.calls, u.cost_usd) == (11, 3, 5, 2, 0.5)
    assert u.total_input == 17


class FakeAnthropic:
    def __init__(self, response):
        self.response, self.calls = response, []
        self.messages = NS(create=self._create)
        self.beta = NS(messages=NS(create=self._create_beta))

    async def _create(self, **kw):
        self.calls.append(("messages", kw))
        return self.response

    async def _create_beta(self, **kw):
        self.calls.append(("beta", kw))
        return self.response


def anthropic_response(text='{"a": 1}', stop="end_turn"):
    return NS(stop_reason=stop, content=[NS(type="thinking"), NS(type="text", text=text)],
              usage=NS(input_tokens=50, output_tokens=7, cache_read_input_tokens=1000, cache_creation_input_tokens=0))


def test_anthropic_request_and_answer(tmp_path):
    client = FakeAnthropic(anthropic_response())
    stage = StageSettings("anthropic", "sonnet", "low", thinking="off", max_tokens=4000)
    p = AnthropicProvider(stage, profile("anthropic"), "SYSTEM", SCHEMA, tmp_path, client=client)
    data, usage = asyncio.run(p.ask("QUJD", "hi"))
    assert data == {"a": 1} and usage.cache_read_tokens == 1000 and usage.calls == 1
    kind, kw = client.calls[0]
    assert kind == "beta" and kw["fallbacks"] == "default"          # sonnet 5.5 -> server-side fallback
    assert kw["model"] == "claude-sonnet-5-5"                        # alias resolved
    assert kw["system"][0]["cache_control"] == {"type": "ephemeral"}  # catalog cached
    assert kw["output_config"] == {"format": {"type": "json_schema", "schema": SCHEMA}, "effort": "low"}
    assert kw["thinking"] == {"type": "between_tools"}
    assert kw["messages"][0]["content"][0]["type"] == "image"


def test_anthropic_refusal_and_plain_endpoint(tmp_path):
    client = FakeAnthropic(anthropic_response(stop="refusal"))
    prof = profile("anthropic")
    prof.fallbacks = False
    p = AnthropicProvider(StageSettings("anthropic", "claude-haiku-5-5", None), prof, "S", SCHEMA, tmp_path, client=client)
    with pytest.raises(ProviderError, match="declined"):
        asyncio.run(p.ask("QUJD", "hi"))
    kind, kw = client.calls[0]
    assert kind == "messages" and "thinking" not in kw and "effort" not in kw["output_config"]


def test_thinking_off_mapping():
    assert thinking_off("claude-sonnet-5-5") == {"type": "between_tools"}
    assert thinking_off("claude-opus-5-5") is None
    assert thinking_off("claude-haiku-5-5") == {"type": "disabled"}


class FakeOpenAI:
    def __init__(self, content='{"a": 2}', finish="stop"):
        self.calls = []
        resp = NS(choices=[NS(finish_reason=finish, message=NS(content=content))],
                  usage=NS(prompt_tokens=120, completion_tokens=9, prompt_tokens_details=NS(cached_tokens=100)))

        async def create(**kw):
            self.calls.append(kw)
            return resp
        self.chat = NS(completions=NS(create=create))


def test_openai_json_schema(tmp_path):
    client = FakeOpenAI()
    p = OpenAICompatProvider(StageSettings("openai", "gpt-x", "low"), profile("openai"), "SYS", SCHEMA, tmp_path,
                             client=client)
    data, usage = asyncio.run(p.ask("QUJD", "hi"))
    kw = client.calls[0]
    assert data == {"a": 2} and usage.input_tokens == 20 and usage.cache_read_tokens == 100
    assert kw["response_format"]["type"] == "json_schema" and kw["response_format"]["json_schema"]["strict"]
    assert kw["messages"][0]["content"] == "SYS"            # schema enforced by the server: no instruction
    assert "max_completion_tokens" in kw and "reasoning_effort" not in kw
    assert kw["messages"][1]["content"][1]["image_url"]["url"].startswith("data:image/jpeg;base64,")


def test_several_images_in_one_request(tmp_path):
    client = FakeOpenAI()
    p = OpenAICompatProvider(StageSettings("openai", "gpt-x", "low"), profile("openai"), "SYS", SCHEMA, tmp_path,
                             client=client)
    asyncio.run(p.ask(["QUJD", "REVG", "R0hJ"], "hi"))
    parts = client.calls[0]["messages"][1]["content"]
    assert [x["type"] for x in parts] == ["text", "image_url", "image_url", "image_url"]
    a = FakeAnthropic(anthropic_response())
    req = AnthropicProvider(StageSettings("anthropic", "sonnet", "low"), profile("anthropic"), "S", SCHEMA,
                            tmp_path, client=a).request(["QUJD", "REVG"], "hi")
    assert [x["type"] for x in req["messages"][0]["content"]] == ["image", "image", "text"]


def test_openai_json_object_and_effort(tmp_path):
    client = FakeOpenAI(content="```json\n{\"a\": 3}\n```")
    prof = profile("ollama")
    prof.send_effort = True
    p = OpenAICompatProvider(StageSettings("ollama", "llava", "low"), prof, "SYS", SCHEMA, tmp_path, client=client)
    data, _ = asyncio.run(p.ask("QUJD", "hi"))
    kw = client.calls[0]
    assert data == {"a": 3}
    assert kw["response_format"] == {"type": "json_object"}
    assert "JSON schema" in kw["messages"][0]["content"]   # schema goes into the prompt
    assert kw["reasoning_effort"] == "low" and "max_tokens" in kw


def test_openai_needs_key(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(ProviderError, match="OPENAI_API_KEY"):
        OpenAICompatProvider(StageSettings("openai", "gpt-x", None), profile("openai"), "S", SCHEMA, tmp_path)


def test_openai_truncated_answer(tmp_path):
    p = OpenAICompatProvider(StageSettings("groq", "m", None), profile("groq"), "S", SCHEMA, tmp_path,
                             client=FakeOpenAI(finish="length"))
    with pytest.raises(ProviderError, match="max_tokens"):
        asyncio.run(p.ask("QUJD", "hi"))
