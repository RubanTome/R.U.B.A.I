"""Token counting: how many tokens Claude read and wrote for an answer.

- input: new tokens Claude read (your question, tool results...);
- cache_read: tokens re-read from the prompt cache (the system prompt and the
  earlier conversation), much cheaper on your plan's limits;
- cache_write: tokens written to the cache for the next questions;
- output: tokens Claude wrote (its answer, its thinking and its tool calls).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

FIELDS = {
    "input": "input_tokens",
    "cache_read": "cache_read_input_tokens",
    "cache_write": "cache_creation_input_tokens",
    "output": "output_tokens",
}


@dataclass
class Usage:
    input: int = 0
    cache_read: int = 0
    cache_write: int = 0
    output: int = 0

    @classmethod
    def from_api(cls, data: Any) -> Usage:
        """Read a usage block from the Claude API or Claude Code (dict or object)."""
        if data is None:
            return cls()

        def get(name: str) -> int:
            value = data.get(name) if isinstance(data, dict) else getattr(data, name, 0)
            try:
                return int(value or 0)
            except (TypeError, ValueError):
                return 0

        return cls(**{field: get(api_name) for field, api_name in FIELDS.items()})

    def __add__(self, other: Usage) -> Usage:
        return Usage(
            *(getattr(self, f) + getattr(other, f) for f in FIELDS)  # same order
        )

    def merge_max(self, other: Usage) -> Usage:
        """Keep the highest value of each counter (streamed counts only grow)."""
        return Usage(*(max(getattr(self, f), getattr(other, f)) for f in FIELDS))

    @property
    def total(self) -> int:
        return self.input + self.cache_read + self.cache_write + self.output

    def to_dict(self) -> dict[str, int]:
        return {**asdict(self), "total": self.total}


class UsageMeter:
    """Follows Claude Code's streamed events and counts tokens as they come.

    One answer can contain several messages (one per tool round): finished
    messages are added up, and the message being written is counted live.
    """

    def __init__(self) -> None:
        self.done = Usage()
        self.current = Usage()
        # Number of model calls so far (one per tool round).
        self.steps = 0
        # Size of the context read by the last finished step, in tokens.
        self.last_context = 0

    def feed(self, event: dict[str, Any]) -> bool:
        """Read one API stream event. Returns True when the counts changed."""
        kind = event.get("type")
        if kind == "message_start":
            self.steps += 1
            self.current = Usage.from_api((event.get("message") or {}).get("usage"))
            return True
        if kind == "message_delta" and event.get("usage"):
            before = self.current
            self.current = self.current.merge_max(Usage.from_api(event["usage"]))
            return self.current != before
        if kind == "message_stop":
            c = self.current
            self.last_context = c.input + c.cache_read + c.cache_write
            self.done = self.done + self.current
            self.current = Usage()
        return False

    @property
    def usage(self) -> Usage:
        return self.done + self.current
