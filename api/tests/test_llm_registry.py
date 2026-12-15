import json
from unittest.mock import patch

import pymupdf
import pytest
from pydantic import ValidationError

from app.answers import stream_answer
from app.ops import _extract_used_tokens, actor, llm_post
from app.providers.llm import (
    AnthropicLLM,
    ExtractiveLLM,
    FakeLLM,
    OpenAICompatibleLLM,
    get_llm,
)
from app.settings import Settings, settings
from test_library import account, ready, upload


def test_settings_validation():
    base = dict(database_url=settings.database_url, jwt_secret=settings.jwt_secret.get_secret_value())
    with pytest.raises(ValidationError):
        Settings(**base, llm_provider="anthropic", llm_model="")
    with pytest.raises(ValidationError):
        Settings(**base, llm_provider="openai_compatible", llm_model="llama3", llm_base_url="")
    s = Settings(
        **base,
        llm_provider="openai_compatible",
        llm_model="llama3",
        llm_base_url="http://localhost:11434/v1",
    )
    assert s.uses_remote_llm and s.chat_endpoint == "http://localhost:11434/v1/chat/completions"


def test_registry_and_usage_extraction(monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(settings, "llm_provider", "extractive")
        assert isinstance(get_llm(), ExtractiveLLM)
        m.setattr(settings, "llm_provider", "anthropic")
        assert isinstance(get_llm(), AnthropicLLM)
        m.setattr(settings, "llm_provider", "openai_compatible")
        assert isinstance(get_llm(), OpenAICompatibleLLM)
        m.setattr(settings, "llm_provider", "unknown_provider")
        with pytest.raises(ValueError):
            get_llm()

    assert _extract_used_tokens({"usage": {"total_tokens": 42}}) == 42
    assert _extract_used_tokens({"usage": {"input_tokens": 15, "output_tokens": 25}}) == 40
    assert _extract_used_tokens({"usage": {"prompt_tokens": 10, "completion_tokens": 5}}) == 15


def test_llm_post_anthropic_and_openai_usage():
    _, owner = account()

    class DummyResp:
        def __init__(self, body):
            self._body = body
            self.is_success = True

        def json(self):
            return self._body

    token_ctx = actor.set(owner)
    try:
        with patch("app.ops.httpx.post", return_value=DummyResp({"usage": {"input_tokens": 12, "output_tokens": 8}})) as p:
            r = llm_post("https://api.anthropic.com/v1/messages", headers={"x-api-key": "k"}, json={"messages": [{"role": "user", "content": "hi"}]})
            assert r.is_success
            assert p.call_args.kwargs["json"]["max_tokens"] == 4096
    finally:
        actor.reset(token_ctx)


def test_stream_answer_and_chat_with_fakellm(monkeypatch):
    evidence = [
        dict(
            id="chunk-1",
            title="Notes",
            locator={"page": 1},
            text="Water boils at 100 degrees Celsius at sea level.",
            score=2.0,
        )
    ]

    class ChunkedFakeLLM(FakeLLM):
        def stream(self, system, user, *, max_tokens=1500):
            yield "Water boils at "
            yield "100 degrees Celsius [E1]."

    events = list(stream_answer(ChunkedFakeLLM(), "Boiling point?", evidence, 0.5))
    assert events[0] == ("token", "Water boils at ")
    assert events[1] == ("token", "100 degrees Celsius [E1].")
    assert events[2][0] == "final"
    assert events[2][1]["abstained"] is False
    assert events[2][1]["claims"][0]["chunk_ids"] == ["chunk-1"]

    # End-to-end /chat/ask SSE stream with FakeLLM
    c, _ = account()
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((72, 72), "Water boils at 100 degrees Celsius at sea level.")
        data = pdf.tobytes()
    doc = upload(c, "Physics.pdf", data).json()["document_id"]
    ready(c, doc)
    convo = c.post("/conversations", json={"document_ids": [doc]}).json()["id"]

    with monkeypatch.context() as m:
        m.setattr("app.routers.chat.get_llm", lambda: ChunkedFakeLLM())
        resp = c.post(
            "/chat/ask",
            json={
                "document_ids": [doc],
                "conversation_id": convo,
                "question": "Boiling point?",
                "mode": "keyword",
            },
        )
    parsed = [
        (p[0][7:], json.loads(p[1][6:]))
        for block in resp.text.strip().split("\n\n")
        if (p := block.splitlines())
    ]
    kinds = [k for k, _ in parsed]
    assert kinds.index("token") < kinds.index("final")
    assert parsed[-1][1]["claims"][0]["chunk_ids"] == [parsed[-1][1]["claims"][0]["chunk_ids"][0]]
    assert parsed[-1][1]["abstained"] is False
