"""Provider-independent LLM interface plus the mock used for testing.

No real provider exists in this release: integrating one (and paying for it) needs separate approval.
A future provider implements `LLMProvider` and is selected with AI_PROVIDER; its API key would be a
backend-only secret and must never reach the frontend, Git or logs.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class LLMRequest:
    system: str
    user_text: str
    max_output_tokens: int


@dataclass(frozen=True)
class Usage:
    input_tokens: int
    output_tokens: int


@dataclass(frozen=True)
class LLMResponse:
    text: str
    usage: Usage | None  # None = the provider did not report billable usage


class ProviderTimeout(Exception):
    """No answer in time. The request may still have been billed: usage is unknown."""


class ProviderError(Exception):
    def __init__(self, code: str, billable: bool, retryable: bool = False):
        super().__init__(code)
        self.code = code
        self.billable = billable  # False only when the provider guarantees no charge (e.g. rejected before processing)
        self.retryable = retryable


class LLMProvider(Protocol):
    name: str

    def complete(self, request: LLMRequest, timeout_seconds: float) -> LLMResponse: ...


@dataclass
class MockLLMProvider:
    """Scriptable fake. Each call pops the next behaviour; with none left it answers successfully.

    A behaviour is an LLMResponse, an Exception to raise, or a callable(request) -> LLMResponse.
    `calls` records every request (tests assert how often the 'provider' was reached)."""

    script: list[object] = field(default_factory=list)
    name: str = "mock"
    calls: list[LLMRequest] = field(default_factory=list)
    delay_seconds: float = 0.0

    def complete(self, request: LLMRequest, timeout_seconds: float) -> LLMResponse:
        self.calls.append(request)
        if self.delay_seconds:
            time.sleep(self.delay_seconds)
        behaviour = self.script.pop(0) if self.script else None
        if isinstance(behaviour, Exception):
            raise behaviour
        if isinstance(behaviour, LLMResponse):
            return behaviour
        if callable(behaviour):
            fn: Callable[[LLMRequest], LLMResponse] = behaviour  # type: ignore[assignment]
            return fn(request)
        return LLMResponse(text="{}", usage=Usage(input_tokens=len(request.user_text), output_tokens=20))
