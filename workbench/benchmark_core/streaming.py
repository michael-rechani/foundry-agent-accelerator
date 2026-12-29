"""Time to first token from a streamed Responses API reply, shared by the Lab and the command-line Quick Check.

A streamed reply is read event by event. The clock stops at the first piece of answer text (an
`response.output_text.delta` with text), so a reply that thinks or calls tools first is timed to its first words, not
to its first event. The reply's final event carries the whole `Response`, which is read exactly like a reply that
wasn't streamed, so scoring, usage and pricing don't change.

Only a reply that was really streamed has a time to first token. A reply that wasn't streamed, or that streamed no
text, has None: not measured, never 0. The text is never kept here; only the final `Response` is returned.
"""
from __future__ import annotations

from benchmark_core.targets import TurnFailed

TEXT_DELTA = "response.output_text.delta"
FINAL_EVENTS = frozenset({"response.completed", "response.incomplete", "response.failed"})


def _field(item, name):
    return item.get(name) if isinstance(item, dict) else getattr(item, name, None)


class StreamTimer:
    """Watches one reply's events. `started` is the clock reading taken just before the question was sent."""

    def __init__(self, started, clock):
        self.started, self.clock = started, clock
        self.first_token_seconds = None
        self.response = None

    def see(self, event):
        kind = _field(event, "type")
        if kind == TEXT_DELTA:
            if self.first_token_seconds is None and _field(event, "delta"):
                self.first_token_seconds = max(0.0, self.clock() - self.started)
        elif kind in FINAL_EVENTS:
            self.response = _field(event, "response")
        elif kind == "error":
            # The stream ended without a final reply. Nothing in the event is kept: it may quote the question.
            raise TurnFailed("incomplete")

    def finish(self):
        """(final Response, seconds to first token or None). A stream that ended without a final reply raises."""
        if self.response is None:
            raise TurnFailed("incomplete")
        return self.response, self.first_token_seconds


async def read_stream(stream, *, started, clock):
    """Read an async event stream to its end; returns `StreamTimer.finish()`. The stream is always closed."""
    timer = StreamTimer(started, clock)
    try:
        async for event in stream:
            timer.see(event)
    finally:
        close = getattr(stream, "close", None)
        if close is not None:
            await close()
    return timer.finish()


def read_stream_sync(stream, *, started, clock):
    """Like `read_stream`, for the sync SDK's event stream."""
    timer = StreamTimer(started, clock)
    try:
        for event in stream:
            timer.see(event)
    finally:
        close = getattr(stream, "close", None)
        if close is not None:
            close()
    return timer.finish()
