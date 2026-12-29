"""Time to first token from a streamed Responses API reply, shared by the Lab and the command-line Quick Check.

A streamed reply is read event by event. The clock stops at the first piece of answer text (an
`response.output_text.delta` with text), so a reply that thinks or calls tools first is timed to its first words, not
to its first event. The reply's final event carries the whole `Response`, which is read exactly like a reply that
wasn't streamed, so scoring, usage and pricing don't change.

Only a reply that was really streamed has a time to first token. A reply that wasn't streamed, that streamed no text,
or whose first text came back no later than the clock can tell apart (a non-positive reading) has None: not measured,
never 0. Time it with `CLOCK`, a high-resolution clock; `time.monotonic` ticks only every ~16 ms on Windows. The text
is never kept here; only the final `Response` is returned.

Once the stream has opened, a failure is never something to send again: the reply may already be billed. A timeout
while reading is `StreamTimedOut` (still a timeout), a lost connection is TurnFailed("incomplete"). Failures while
opening the request are raised by the caller's own `create(..., stream=True)` call, before these readers run, and keep
whatever retry rules the caller has. Reading stops at the first final event, so a transport error after it can't
discard a finished reply and its usage.
"""
from __future__ import annotations

import time

import scoring_contract
from benchmark_core.targets import TIMEOUT_REASON, TurnFailed
from safety_errors import CONTENT_FILTER_CODES, ContentFilterBlocked, is_content_filter_error

CLOCK = time.perf_counter
TEXT_DELTA = "response.output_text.delta"
FINAL_EVENTS = frozenset({"response.completed", "response.incomplete", "response.failed"})


class StreamTimedOut(TurnFailed, TimeoutError):
    """The reply timed out after its stream opened. It counts as a timeout, but is a TurnFailed so no caller sends
    the request again."""

    outcome = scoring_contract.ERROR_TIMEOUT
    plain_reason = TIMEOUT_REASON

    def __init__(self):
        super().__init__("timeout")


def _field(item, name):
    return item.get(name) if isinstance(item, dict) else getattr(item, name, None)


def _filter_coded(event):
    """True when a stream `error` event names a content-filter block, at its top level or in a nested error."""
    for holder in (event, _field(event, "error")):
        code = _field(holder, "code") if holder is not None else None
        if isinstance(code, str) and code.lower() in CONTENT_FILTER_CODES:
            return True
    return False


def _names(problem):
    # httpx and the OpenAI SDK are matched by class name so this module needs neither installed.
    return {(cls.__module__.split(".")[0], cls.__name__) for cls in type(problem).__mro__}


def _timed_out(problem):
    return isinstance(problem, TimeoutError) or bool({name for _, name in _names(problem)}
                                                     & {"TimeoutException", "APITimeoutError"})


def _dropped(problem):
    """True when `problem` is a lost connection rather than a timeout: the reply started but never finished."""
    names = _names(problem)
    if _timed_out(problem):
        return False
    return (isinstance(problem, ConnectionError) or ("httpx", "TransportError") in names
            or ("openai", "APIConnectionError") in names)


class StreamTimer:
    """Watches one reply's events. `started` is the `clock` reading taken just before the question was sent."""

    def __init__(self, started, clock=None):
        self.started, self.clock = started, clock or CLOCK
        self.first_token_seconds = None
        self.text_seen = False
        self.response = None
        self.done = False

    def see(self, event):
        kind = _field(event, "type")
        if kind == TEXT_DELTA:
            if not self.text_seen and _field(event, "delta"):
                self.text_seen = True
                elapsed = self.clock() - self.started
                self.first_token_seconds = elapsed if elapsed > 0 else None
        elif kind in FINAL_EVENTS:
            self.response, self.done = _field(event, "response"), True
        elif kind == "error":
            # Nothing in the event is kept: it may quote the question.
            if _filter_coded(event):
                raise ContentFilterBlocked()
            raise TurnFailed("incomplete")

    def finish(self):
        """(final Response, seconds to first token or None). A stream that ended without a final reply raises."""
        if self.response is None:
            raise TurnFailed("incomplete")
        return self.response, self.first_token_seconds


async def read_stream(stream, *, started, clock=None):
    """Read an async event stream to its end; returns `StreamTimer.finish()`. The stream is always closed, also when
    the read is cancelled, so a stopped question doesn't keep its reply streaming.

    A connection lost after the stream started is an incomplete answer, TurnFailed("incomplete"); a timeout is
    `StreamTimedOut`. Cancellation and content-filter blocks propagate unchanged. Reading stops at the final event.
    """
    timer = StreamTimer(started, clock)
    try:
        async for event in stream:
            timer.see(event)
            if timer.done:
                break
    except Exception as problem:
        _reraise(problem)
    finally:
        close = getattr(stream, "close", None)
        if close is not None:
            await close()
    return timer.finish()


def read_stream_sync(stream, *, started, clock=None):
    """`read_stream` for a blocking event stream, read in a worker thread (`experiments.py run`). Stopping the run
    doesn't stop that thread, exactly like a reply that isn't streamed: the call ends when its reply does."""
    timer = StreamTimer(started, clock)
    try:
        for event in stream:
            timer.see(event)
            if timer.done:
                break
    except Exception as problem:
        _reraise(problem)
    finally:
        close = getattr(stream, "close", None)
        if close is not None:
            close()
    return timer.finish()


def _reraise(problem):
    if is_content_filter_error(problem) or isinstance(problem, TurnFailed):
        raise problem
    if _timed_out(problem):
        raise StreamTimedOut() from None
    if _dropped(problem):
        raise TurnFailed("incomplete") from None
    raise problem