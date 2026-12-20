"""Routing log for hosted Lab agents: which model the Foundry model router chose for each model call.

This stays outside main.py so the runtime hook is a single line. Everything here is best effort:
a missing session id or an unexpected response shape never fails a model call, and nothing from
a prompt, a document or a reply is logged.

It only reads. A per-conversation router session id and prompt cache key were measured on a scratch
hosted agent and did not raise cache hits or cut latency, so they are not sent.
"""
import contextlib
import hashlib
import json
import logging
import os

LOGGER = logging.getLogger("agent_runtime.router")
LAB_LOGGER = "uvicorn.error"
MAX_TEXT = 64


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


def router_chat_middleware(model_name):
    """Chat middleware that logs the router's choice after each model call; an empty list for other models."""
    if "router" not in (model_name or "").lower():
        return []
    from agent_framework import ChatMiddleware

    # The hosted process sets no level, so INFO lines would be dropped without this.
    LOGGER.setLevel(logging.INFO)

    class RouterLogMiddleware(ChatMiddleware):
        async def process(self, context, call_next):
            await call_next()
            key = conversation_key(platform_session_id())
            result = getattr(context, "result", None)
            if getattr(context, "stream", False):
                if hasattr(result, "with_update_transform"):
                    result.with_update_transform(_watch_completed(key))
            else:
                log_routing(getattr(result, "raw_representation", None), key)

    return [RouterLogMiddleware()]


def _watch_completed(key):
    def watch(update):
        event = getattr(update, "raw_representation", None)
        if getattr(event, "type", None) == "response.completed":
            log_routing(getattr(event, "response", None), key)
        return update

    return watch
