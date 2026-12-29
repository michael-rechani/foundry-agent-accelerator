"""Routing log for hosted Lab agents: which model the Foundry model router chose for each model call.

This stays outside main.py so the runtime hook is a single line. Everything here is best effort:
a missing session id or an unexpected response shape never fails a model call, and nothing from
a prompt, a document or a reply is logged.

It only reads model calls. A per-conversation router session id and prompt cache key were measured on a scratch
hosted agent and did not raise cache hits or cut latency, so they are not sent.

A hosted reply names the agent, not the model the router picked, and its usage sums every model call of the turn, so
the Lab couldn't price it. `install_reply_model_calls` adds each call's reported model and token counts to the reply's
public metadata under MODEL_CALLS_KEY (names and counts only, never text), and the Lab prices each call at the model
that answered it (library_preview.usage_records).
"""
import collections
import contextlib
import hashlib
import json
import logging
import os
import threading

LOGGER = logging.getLogger("agent_runtime.router")
LAB_LOGGER = "uvicorn.error"
MAX_TEXT = 64
# The reply metadata key, and the Responses API's limits on a metadata value and on the number of keys.
MODEL_CALLS_KEY = "lab_model_calls"
MAX_METADATA_VALUE = 512
MAX_METADATA_KEYS = 16
# Requests whose model calls are being collected; bounded so a reply that never finishes can't leak.
MAX_OPEN_REQUESTS = 256
_OPEN = collections.OrderedDict()
_LOCK = threading.Lock()


def platform_session_id():
    """The hosted session that serves this request, or None outside a hosted request."""
    try:
        from azure.ai.agentserver.core import get_request_context

        session_id = get_request_context().session_id
    except Exception:
        session_id = None
    session_id = session_id or os.environ.get("FOUNDRY_AGENT_SESSION_ID")
    return session_id.strip() if isinstance(session_id, str) and session_id.strip() else None


def conversation_key(session_id):
    """An opaque, stable key that lets the log lines of one conversation be grouped without raw ids."""
    if not session_id:
        return None
    return "lab-" + hashlib.sha256(session_id.encode("utf-8")).hexdigest()[:32]


def _field(source, name):
    if isinstance(source, dict):
        return source.get(name)
    value = getattr(source, name, None)
    if value is None:
        extra = getattr(source, "model_extra", None)
        if isinstance(extra, dict):
            return extra.get(name)
    return value


def _short(value):
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return None
    return value[:MAX_TEXT] if isinstance(value, str) else value


def routing_summary(response):
    """Pick the router's choice and the token counts out of one response. Returns None if there is nothing."""
    if response is None:
        return None
    details = _field(_field(response, "model_selection_details"), "model_router_details")
    summary = {"model": _short(_field(response, "model"))}
    if isinstance(details, dict):
        summary["mode"] = _short(details.get("mode"))
        affinity = details.get("session_affinity")
        if isinstance(affinity, dict):
            for name in ("strategy", "source", "decision"):
                summary["affinity_" + name] = _short(affinity.get(name))
        attempts = []
        for entry in details.get("routing_trace") or []:
            for attempt in (entry.get("attempts") or []) if isinstance(entry, dict) else []:
                if not isinstance(attempt, dict):
                    continue
                result = attempt.get("result")
                status = result.get("status") if isinstance(result, dict) else None
                attempts.append(f"{_short(attempt.get('model'))}:{_short(status)}")
        if attempts:
            summary["attempts"] = attempts[:8]
    usage = _field(response, "usage")
    input_details = _field(usage, "input_tokens_details")
    summary["input_tokens"] = _short(_field(usage, "input_tokens"))
    summary["cached_tokens"] = _short(_field(input_details, "cached_tokens"))
    summary["output_tokens"] = _short(_field(usage, "output_tokens"))
    summary = {key: value for key, value in summary.items() if value is not None}
    return summary or None


def _count(value):
    return value if type(value) is int and value >= 0 else None


def _succeeded(status):
    if isinstance(status, str) and status.isdigit():
        status = int(status)
    return type(status) is int and 200 <= status < 300


def routed_pick(response):
    """The one model the router's trace says answered this call, or None when the trace names none, or more than
    one, with a successful result, or has a successful attempt with no model name. Only the model's name is read."""
    details = _field(_field(response, "model_selection_details"), "model_router_details")
    if not isinstance(details, dict):
        return None
    picks = set()
    for entry in details.get("routing_trace") or []:
        for attempt in (entry.get("attempts") or []) if isinstance(entry, dict) else []:
            result = attempt.get("result") if isinstance(attempt, dict) else None
            model = attempt.get("model") if isinstance(attempt, dict) else None
            if isinstance(result, dict) and _succeeded(result.get("status")):
                # An unnamed success could be any model, so the call can't be priced exactly.
                if not isinstance(model, str) or not model.strip():
                    return None
                picks.add(model.strip())
    pick = picks.pop() if len(picks) == 1 else None
    return pick if pick and len(pick) <= MAX_TEXT and "router" not in pick.lower() else None


def model_call(response):
    """(reported model, input, cached, output tokens) for one model call, or None when any of them is missing.

    The service leaves out the cached-token count when nothing was cached, so an omitted count is 0. A call that
    reports only the router's name (a hosted tool-call round can) is named by the router's own trace of the model
    that answered it, when that trace names exactly one; otherwise the router's name stays. Nothing else is filled in.
    """
    model = _field(response, "model")
    if isinstance(model, str) and "router" in model.lower():
        model = routed_pick(response) or model
    usage = _field(response, "usage")
    input_tokens, output_tokens = _count(_field(usage, "input_tokens")), _count(_field(usage, "output_tokens"))
    if not isinstance(model, str) or not model.strip() or len(model) > MAX_TEXT or None in (input_tokens, output_tokens):
        return None
    details = _field(usage, "input_tokens_details")
    raw_cached = _field(details, "cached_tokens") if details is not None else None
    cached = 0 if raw_cached is None else _count(raw_cached)
    if cached is None or cached > input_tokens:
        return None
    return [model.strip(), input_tokens, cached, output_tokens]


def model_calls_value(calls):
    """The metadata value for one reply's model calls: a JSON list of [model, input, cached, output] in call order,
    or, if that is too long, one [model, calls, input, cached, output] total per model with the last call's model
    last. None when a call wasn't fully reported (an incomplete breakdown must not look complete)."""
    if not calls or any(call is None for call in calls):
        return None
    value = json.dumps({"v": 1, "calls": calls}, separators=(",", ":"))
    if len(value) <= MAX_METADATA_VALUE:
        return value
    totals = {}
    for model, *counts in calls:
        total = totals.pop(model, [model, 0, 0, 0, 0])
        total[1] += 1
        for index, count in enumerate(counts, start=2):
            total[index] += count
        totals[model] = total  # re-inserted, so the last call's model ends up last
    value = json.dumps({"v": 1, "models": list(totals.values())}, separators=(",", ":"))
    return value if len(value) <= MAX_METADATA_VALUE else None


def _request_key():
    """(id, context) of the hosted request being served, or None. Outside a request the host returns one shared,
    empty context, so a context with nothing set is no request: calls of different requests must never mix."""
    try:
        from azure.ai.agentserver.core import get_request_context

        context = get_request_context()
        if all(getattr(context, name, None) is None
               for name in ("call_id", "user_id", "session_id", "original_subject")):
            return None
    except Exception:
        return None
    return (id(context), context)


def record_model_call(response, request=None):
    """Remember one model call of the current hosted request. Never raises."""
    request = request or _request_key()
    if request is None:
        return
    with _LOCK:
        entry = _OPEN.get(request[0])
        if entry is None or entry[0] is not request[1]:
            entry = (request[1], [])
            _OPEN[request[0]] = entry
            while len(_OPEN) > MAX_OPEN_REQUESTS:
                _OPEN.popitem(last=False)
        try:
            entry[1].append(model_call(response))
        except Exception:
            entry[1].append(None)


def take_model_calls(request=None):
    """The current request's model calls, removed from the collector, or None."""
    request = request or _request_key()
    if request is None:
        return None
    with _LOCK:
        entry = _OPEN.get(request[0])
        if entry is None or entry[0] is not request[1]:
            return None
        del _OPEN[request[0]]
        return entry[1]


def add_model_calls(response_envelope, calls):
    """Put one reply's model calls in its public metadata (a dict of str to str), within the API's limits.

    Any MODEL_CALLS_KEY already there (for example copied from the request's metadata) is always removed first, so
    a reply carries only what this runtime collected, or nothing.
    """
    if not isinstance(response_envelope, dict):
        return False
    metadata = response_envelope.get("metadata")
    metadata = dict(metadata) if isinstance(metadata, dict) else {}
    stale = metadata.pop(MODEL_CALLS_KEY, None) is not None
    value = model_calls_value(calls) if calls else None
    if value is None or len(metadata) >= MAX_METADATA_KEYS:
        if stale:
            response_envelope["metadata"] = metadata
        return False
    metadata[MODEL_CALLS_KEY] = value
    response_envelope["metadata"] = metadata
    return True


def install_reply_model_calls():
    """Make each finished hosted reply carry its model calls (see the module docstring). Idempotent; never raises.

    It wraps ResponseEventStream.emit_completed, emit_incomplete and emit_failed, which build the final reply from the
    stream's public `response` envelope, so the calls are added just before the reply is sent. Any MODEL_CALLS_KEY the
    envelope already holds is replaced or removed, never passed through.
    """
    try:
        from azure.ai.agentserver.responses.streaming import ResponseEventStream
    except Exception:
        try:
            from azure.ai.agentserver.responses import ResponseEventStream
        except Exception:
            return False
    for name in ("emit_completed", "emit_incomplete", "emit_failed"):
        original = getattr(ResponseEventStream, name, None)
        if original is None or getattr(original, "_lab_model_calls", False):
            continue

        def emit(self, *args, _original=original, **kwargs):
            with contextlib.suppress(Exception):
                add_model_calls(self.response, take_model_calls())
            return _original(self, *args, **kwargs)

        emit._lab_model_calls = True
        setattr(ResponseEventStream, name, emit)
    return True


def log_routing(response, key, logger=None):
    summary = routing_summary(response)
    if summary is None:
        return None
    if key:
        summary["session_key"] = key
    (logger or LOGGER).info("router_turn %s", json.dumps(summary, sort_keys=True))
    with contextlib.suppress(Exception):
        from opentelemetry import trace

        span = trace.get_current_span()
        if span.is_recording():
            span.add_event("router.model_selection", {
                name: json.dumps(value) if isinstance(value, list) else value for name, value in summary.items()
            })
    return summary


def log_lab_routing(response):
    """Log the router's choice for a model call the Lab makes itself, on the Lab's own log.

    Responses that carry no model_selection_details (not routed) are skipped. Never raises.
    """
    try:
        if _field(response, "model_selection_details") is None:
            return None
        return log_routing(response, None, logging.getLogger(LAB_LOGGER))
    except Exception:
        return None


def router_chat_middleware(routed):
    """Chat middleware that logs the router's choice after each model call (`routed`, main.model_is_router); an
    empty list for other models."""
    if routed is not True:
        return []
    from agent_framework import ChatMiddleware

    # The hosted process sets no level, so INFO lines would be dropped without this.
    LOGGER.setLevel(logging.INFO)

    class RouterLogMiddleware(ChatMiddleware):
        async def process(self, context, call_next):
            await call_next()
            key = conversation_key(platform_session_id())
            request = _request_key()
            result = getattr(context, "result", None)
            if getattr(context, "stream", False):
                if hasattr(result, "with_update_transform"):
                    result.with_update_transform(_watch_completed(key, request))
            else:
                response = getattr(result, "raw_representation", None)
                record_model_call(response, request)
                log_routing(response, key)

    return [RouterLogMiddleware()]


def _watch_completed(key, request=None):
    def watch(update):
        event = getattr(update, "raw_representation", None)
        if getattr(event, "type", None) in ("response.completed", "response.incomplete"):
            response = getattr(event, "response", None)
            record_model_call(response, request)
            log_routing(response, key)
        return update

    return watch
