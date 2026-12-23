from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass


@dataclass(frozen=True)
class ModelTarget:
    provider: str
    model: str


@dataclass
class Usage:
    input_tokens: int | None = None
    output_tokens: int | None = None
    reasoning_tokens: int | None = None  # Already included in output_tokens; never add twice.


@dataclass
class Completion:
    text: str = ""
    tool_call: tuple[str, dict] | None = None
    usage: Usage | None = None


@dataclass
class StreamChunk:
    text: str = ""
    usage: Usage | None = None
    finished: bool = False


class ProviderError(Exception):
    """Public error contains only a category, never an upstream body or credential."""
    def __init__(self, category: str, retryable: bool = False, *, retry_after_seconds: float | None = None, usage: Usage | None = None):
        super().__init__(category)
        self.category, self.retryable = category, retryable
        self.retry_after_seconds, self.usage = retry_after_seconds, usage


class PartialStreamError(ProviderError):
    pass


class LLMProvider(ABC):
    @abstractmethod
    async def complete(self, target: ModelTarget, messages: list[dict], *, temperature: float,
                       max_tokens: int, tools: list[dict] | None = None) -> Completion:
        ...

    @abstractmethod
    def stream(self, target: ModelTarget, messages: list[dict], *, temperature: float,
               max_tokens: int) -> AsyncIterator[StreamChunk]:
        ...
