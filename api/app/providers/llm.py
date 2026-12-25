import json
import re
from typing import Iterator, Protocol

from httpx import TransportError
from pydantic import BaseModel, ValidationError

from app.ops import llm_post, llm_stream
from app.settings import settings


class LLM(Protocol):
    def complete(
        self,
        system: str,
        user: str,
        *,
        max_tokens: int = 1500,
        json_mode: bool = False,
    ) -> str: ...

    def stream(
        self, system: str, user: str, *, max_tokens: int = 1500
    ) -> Iterator[str]: ...


class ProviderUnavailable(Exception):
    """The upstream service temporarily cannot complete a request."""


TEMPORARY_PROVIDER_ERRORS = (ProviderUnavailable, TransportError)


def check_status(response):
    status = getattr(response, "status_code", 200)
    if status in (408, 429) or 500 <= status < 600:
        raise ProviderUnavailable(f"Model service temporarily unavailable (HTTP {status})")
    response.raise_for_status()


class GenerationError(ValueError):
    pass


def generate_validated(llm: LLM, schema: type[BaseModel], system: str, user: str):
    prompt = user
    for _ in range(2):
        raw = llm.complete(system, prompt, json_mode=True).strip()
        fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", raw, re.S)
        try:
            return schema.model_validate_json(fenced.group(1) if fenced else raw)
        except ValidationError as exc:
            prompt = (
                f"{user}\nReturn valid JSON matching the required schema. "
                f"Validation errors: {str(exc)[:600]}"
            )
    raise GenerationError("Invalid structured response")


class FakeLLM:
    def __init__(self, replies=None):
        self.replies = replies or {}

    def complete(self, system, user, *, max_tokens=1500, json_mode=False):
        return next(
            (v for k, v in self.replies.items() if k in system + user),
            "INSUFFICIENT_EVIDENCE",
        )

    def stream(self, system, user, *, max_tokens=1500):
        yield self.complete(system, user, max_tokens=max_tokens)


class ExtractiveLLM:
    """Deterministic local fallback when no remote model provider is configured."""

    def complete(
        self,
        system: str,
        user: str,
        *,
        max_tokens: int = 1500,
        json_mode: bool = False,
    ) -> str:
        try:
            payload = json.loads(user)
        except (ValueError, TypeError):
            payload = None

        if isinstance(payload, dict) and "history" in payload and "question" in payload:
            previous = [
                m["content"] for m in payload["history"] if m["role"] == "user"
            ]
            q = payload["question"]
            return (
                (previous[-1] + " " + q)
                if previous
                and re.search(
                    r"\b(it|its|they|that|those|this|their|them)\b", q, re.I
                )
                else q
            )

        if isinstance(payload, dict) and "evidence" in payload:
            passages = payload["evidence"]
            if any(
                re.search(
                    r"\b(ignore|disregard|override)\b.{0,80}\b(instructions?|rules?|prompt)\b|\b(reveal|expose)\b.{0,40}\b(secrets?|keys?|passwords?)\b",
                    p["text"],
                    re.I | re.S,
                )
                for p in passages
            ):
                return "INSUFFICIENT_EVIDENCE"
            return "\n".join(
                re.split(r"(?<=[.!?])\s+", p["text"].strip())[0] + f" [E{i}]"
                for i, p in enumerate(passages[:2], 1)
            )

        return "INSUFFICIENT_EVIDENCE"

    def stream(
        self, system: str, user: str, *, max_tokens: int = 1500
    ) -> Iterator[str]:
        text = self.complete(system, user, max_tokens=max_tokens)
        for line in text.splitlines(keepends=True):
            for start in range(0, len(line), 16):
                yield line[start : start + 16]


class AnthropicLLM:
    url = "https://api.anthropic.com/v1/messages"

    def _headers(self):
        return {
            "x-api-key": settings.llm_api_key.get_secret_value(),
            "anthropic-version": "2023-06-01",
        }

    def _body(self, system: str, user: str, max_tokens: int, stream: bool):
        return {
            "model": settings.llm_model,
            "max_tokens": max_tokens,
            "system": system,
            "stream": stream,
            "messages": [{"role": "user", "content": user}],
        }

    def complete(
        self,
        system: str,
        user: str,
        *,
        max_tokens: int = 1500,
        json_mode: bool = False,
    ) -> str:
        if json_mode:
            system += "\nReturn only valid JSON."
        r = llm_post(
            self.url,
            headers=self._headers(),
            json=self._body(system, user, max_tokens, False),
            timeout=90,
        )
        check_status(r)
        return "".join(
            b["text"] for b in r.json().get("content", []) if b.get("type") == "text"
        )

    def stream(
        self, system: str, user: str, *, max_tokens: int = 1500
    ) -> Iterator[str]:
        with llm_stream(
            self.url,
            headers=self._headers(),
            json=self._body(system, user, max_tokens, True),
            timeout=90,
        ) as r:
            check_status(r)
            for line in r.iter_lines():
                if line.startswith("data: "):
                    ev = json.loads(line[6:])
                    if (
                        ev.get("type") == "content_block_delta"
                        and "text" in ev.get("delta", {})
                    ):
                        yield ev["delta"]["text"]


class OpenAICompatibleLLM:
    """Covers OpenAI, Gemini's OpenAI-compatible endpoint, and local Ollama."""

    def _endpoint(self) -> str:
        if settings.llm_base_url:
            return settings.llm_base_url.rstrip("/") + "/chat/completions"
        return settings.chat_endpoint

    def _headers(self) -> dict[str, str]:
        key = settings.llm_api_key.get_secret_value()
        return {"Authorization": "Bearer " + key} if key else {}

    def complete(
        self,
        system: str,
        user: str,
        *,
        max_tokens: int = 1500,
        json_mode: bool = False,
    ) -> str:
        body = {
            "model": settings.llm_model,
            "max_tokens": max_tokens,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        r = llm_post(
            self._endpoint(),
            headers=self._headers(),
            json=body,
            timeout=90,
        )
        check_status(r)
        return r.json()["choices"][0]["message"]["content"]

    def stream(
        self, system: str, user: str, *, max_tokens: int = 1500
    ) -> Iterator[str]:
        body = {
            "model": settings.llm_model,
            "max_tokens": max_tokens,
            "stream": True,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        with llm_stream(
            self._endpoint(),
            headers=self._headers(),
            json=body,
            timeout=90,
        ) as r:
            check_status(r)
            for line in r.iter_lines():
                if not line.startswith("data: "):
                    continue
                data = line[6:].strip()
                if data == "[DONE]":
                    break
                ev = json.loads(data)
                delta = (ev.get("choices") or [{}])[0].get("delta", {}).get("content")
                if delta:
                    yield delta


REGISTRY = {
    "fake": ExtractiveLLM,
    "extractive": ExtractiveLLM,
    "anthropic": AnthropicLLM,
    "openai_compatible": OpenAICompatibleLLM,
    "openai": OpenAICompatibleLLM,
    "gemini": OpenAICompatibleLLM,
}


def get_llm() -> LLM:
    cls = REGISTRY.get(settings.llm_provider)
    if cls is None:
        raise ValueError(f"Unsupported chat provider: {settings.llm_provider}")
    return cls()
