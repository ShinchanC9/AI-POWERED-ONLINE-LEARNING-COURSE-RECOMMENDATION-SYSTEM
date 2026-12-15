"""Model-agnostic LLM provider interface.

The rest of the system talks to an ``LLMProvider`` only, so the local Ollama
model can be swapped for another backend without touching prompts, validation
or the API. Providers return raw text; parsing and grounding checks happen in
``llm.validate`` regardless of which model produced the text.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


class LLMError(Exception):
    """The provider failed to produce a response (network, timeout, server error)."""


class LLMUnavailable(LLMError):
    """The provider is disabled, unreachable, or temporarily switched off by the circuit breaker."""


class LLMBusy(LLMError):
    """The single generation slot stayed occupied for too long (GPU is shared, one request at a time)."""


@dataclass(frozen=True)
class LLMResult:
    text: str
    model: str
    prompt_tokens: int
    output_tokens: int
    latency_ms: int
    load_ms: int = 0


class LLMProvider(Protocol):
    name: str
    model: str

    def chat(self, system: str, user: str, *, schema: dict, max_tokens: int, temperature: float = 0.2
             ) -> LLMResult: ...

    def available(self) -> bool: ...


class DisabledProvider:
    """Used when the LLM is switched off by configuration: every call falls back immediately."""

    name = "disabled"
    model = "none"

    def chat(self, system, user, *, schema, max_tokens, temperature=0.2) -> LLMResult:
        raise LLMUnavailable("LLM disabled by configuration")

    def available(self) -> bool:
        return False
