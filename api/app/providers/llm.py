import re
from typing import Iterator, Protocol
from pydantic import BaseModel, ValidationError

class LLM(Protocol):
    def complete(self, system: str, user: str, *, max_tokens: int = 1500, json_mode: bool = False) -> str: ...
    def stream(self, system: str, user: str, *, max_tokens: int = 1500) -> Iterator[str]: ...

class GenerationError(Exception):
    pass

def generate_validated(llm: LLM, schema: type[BaseModel], system: str, user: str):
    prompt = user
    for _ in range(2):
        raw = llm.complete(system, prompt, json_mode=True).strip()
        fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", raw, re.S)
        try:
            return schema.model_validate_json(fenced.group(1) if fenced else raw)
        except ValidationError as exc:
            prompt = f"{user}\nReturn valid JSON. Validation errors: {exc.error_count()}"
    raise GenerationError("Invalid structured response")

class FakeLLM:
    def __init__(self, replies=None):
        self.replies = replies or {}

    def complete(self, system, user, *, max_tokens=1500, json_mode=False):
        return next((v for k,v in self.replies.items() if k in system + user), "INSUFFICIENT_EVIDENCE")

    def stream(self, system, user, *, max_tokens=1500):
        yield self.complete(system, user, max_tokens=max_tokens)
