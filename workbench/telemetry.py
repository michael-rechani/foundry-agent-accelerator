"""Strictly opt-in, metadata-only OpenTelemetry GenAI telemetry emitter for the Lab.

Emits `invoke_agent` (SpanKind.CLIENT) and `execute_tool` (SpanKind.INTERNAL) spans to
Azure Monitor / Application Insights only when APPLICATIONINSIGHTS_CONNECTION_STRING is
explicitly configured. Also emits one `evaluate.run.completed` span and a few low-cardinality
metrics per finished Lab evaluation run. Never records prompts, replies, tool arguments,
tool receipts, user identifiers, or raw exception messages.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Iterator
from contextlib import contextmanager
import datetime
import json
import logging
import math
import os
import re
from typing import Any

from opentelemetry.trace import SpanKind, Status, StatusCode

LOGGER = logging.getLogger("uvicorn.error")

SERVICE_NAME = "foundry-agent-lab"
TRACER_NAME = "foundry-agent-lab.telemetry"
EVALUATION_RUN_EVENT = "evaluate.run.completed"

PRIVACY_ENV_VARS: dict[str, str] = {
    "OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT": "false",
    "AZURE_TRACING_GEN_AI_CONTENT_RECORDING_ENABLED": "false",
    "ENABLE_SENSITIVE_DATA": "false",
    "APPLICATIONINSIGHTS_STATSBEAT_DISABLED_ALL": "true",
}

ALLOWED_AGENT_KINDS = frozenset({"hosted", "prompt", "preview", "triage"})
ALLOWED_ROUTING_MODES = frozenset({"direct", "multi", "clarify", "fallback", "single"})
ALLOWED_ERROR_CODES = frozenset({
    "timeout",
    "busy",
    "content_filtered",
    "backend_unavailable",
    "incomplete_response",
    "response_too_large",
    "tool_failed",
    "error",
})

_TRUTHY_VALUES = frozenset({"true", "1", "yes"})

AGENT_NAME_PATTERN = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}\Z")
MCP_AGENT_NAME_PATTERN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\Z")
TOOL_NAME_PATTERN = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}\Z")
MODEL_NAME_PATTERN = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,127}\Z")
RUN_ID_PATTERN = re.compile(r"lab-run-[0-9]{14}-[0-9a-f]{6}\Z")
TEST_SET_PATTERN = re.compile(r"[a-z0-9][a-z0-9-]{0,39}\Z")
ALLOWED_RUN_OUTCOMES = frozenset({"done", "stopped", "failed"})


def _parse_bool_env(name: str) -> bool:
    return (os.getenv(name) or "").strip().lower() in _TRUTHY_VALUES


def sanitize_agent_name(value: Any) -> str:
    if isinstance(value, str):
        cleaned = value.strip()
        if AGENT_NAME_PATTERN.fullmatch(cleaned):
            return cleaned
    return "unknown"


def sanitize_mcp_agent_name(value: Any) -> str:
    if isinstance(value, str):
        cleaned = value.strip()
        if MCP_AGENT_NAME_PATTERN.fullmatch(cleaned):
            return cleaned
    return "unknown"


def sanitize_tool_name(value: Any, *, allowed_tools: Collection[str] | None = None) -> str:
    if isinstance(value, str):
        cleaned = value.strip()
        if TOOL_NAME_PATTERN.fullmatch(cleaned) and (allowed_tools is None or cleaned in allowed_tools):
            return cleaned
    return "invalid_tool"


def sanitize_agent_kind(value: Any) -> str:
    if isinstance(value, str):
        cleaned = value.strip().lower()
        if cleaned in ALLOWED_AGENT_KINDS:
            return cleaned
    return "unknown"


def sanitize_routing_mode(value: Any) -> str | None:
    if isinstance(value, str):
        cleaned = value.strip().lower()
        if cleaned in ALLOWED_ROUTING_MODES:
            return cleaned
    return None


def sanitize_error_code(value: Any) -> str:
    if isinstance(value, str):
        cleaned = value.strip().lower()
        if cleaned in ALLOWED_ERROR_CODES:
            return cleaned
    return "error"


def sanitize_model_name(value: Any) -> str | None:
    if isinstance(value, str):
        cleaned = value.strip()
        if MODEL_NAME_PATTERN.fullmatch(cleaned):
            return cleaned
    return None


def sanitize_run_id(value: Any) -> str | None:
    return value if isinstance(value, str) and RUN_ID_PATTERN.fullmatch(value) else None


def sanitize_test_set_id(value: Any) -> str:
    return value if isinstance(value, str) and TEST_SET_PATTERN.fullmatch(value) else "unknown"


def sanitize_run_outcome(value: Any) -> str:
    return value if isinstance(value, str) and value in ALLOWED_RUN_OUTCOMES else "unknown"


def _safe_count(value: Any) -> int | None:
    return value if type(value) is int and 0 <= value <= 1_000_000 else None


def _safe_number(value: Any, high: float) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) and 0 <= value <= high else None


def _safe_time(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.datetime.fromisoformat(value)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=datetime.timezone.utc)
    return moment.astimezone(datetime.timezone.utc).isoformat(timespec="seconds")


def classify_exception_code(exc: BaseException) -> str:
    """Map an exception to a fixed safe error category without reading its message."""
    if isinstance(exc, TimeoutError):
        return "timeout"
    name = type(exc).__name__
    if name == "ModelBudgetWait" or getattr(exc, "status_code", None) == 429:
        return "busy"
    if name == "ContentFilterBlocked":
        return "content_filtered"
    if name == "StreamTooLargeError":
        return "response_too_large"
    return "error"


class _NoOpRecorder:
    """Zero-overhead recorder returned when telemetry is disabled or a span is skipped."""

    __slots__ = ()

    def record_usage(self, usage_records: Iterable[dict[str, Any]] | dict[str, Any] | None) -> None:
        return None

    def mark_error(self, error_code: str | None = None) -> None:
        return None


_NOOP_RECORDER = _NoOpRecorder()


class SpanRecorder:
    """Metadata-only attribute/status recorder for an active OTel span."""

    __slots__ = (
        "_span",
        "_default_error_code",
        "_error_marked",
        "_model",
        "_input_tokens",
        "_output_tokens",
        "_has_input_tokens",
        "_has_output_tokens",
    )

    def __init__(self, span: Any, *, default_error_code: str = "error"):
        self._span = span
        self._default_error_code = sanitize_error_code(default_error_code)
        self._error_marked = False
        self._model: str | None = None
        self._input_tokens = 0
        self._output_tokens = 0
        self._has_input_tokens = False
        self._has_output_tokens = False

    def record_usage(self, usage_records: Iterable[dict[str, Any]] | dict[str, Any] | None) -> None:
        """Record real provider-reported model and non-negative integer token totals."""
        if not usage_records:
            return
        entries = (usage_records,) if isinstance(usage_records, dict) else usage_records
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            raw_model = entry.get("reported_model")
            if not isinstance(raw_model, str) or not raw_model.strip():
                raw_model = entry.get("model")
            safe_model = sanitize_model_name(raw_model)
            if safe_model is not None:
                self._model = safe_model

            input_tokens = entry.get("input_tokens")
            if type(input_tokens) is int and input_tokens >= 0:
                self._input_tokens += input_tokens
                self._has_input_tokens = True

            output_tokens = entry.get("output_tokens")
            if type(output_tokens) is int and output_tokens >= 0:
                self._output_tokens += output_tokens
                self._has_output_tokens = True

        if self._model is not None:
            self._span.set_attribute("gen_ai.response.model", self._model)
        if self._has_input_tokens:
            self._span.set_attribute("gen_ai.usage.input_tokens", self._input_tokens)
        if self._has_output_tokens:
            self._span.set_attribute("gen_ai.usage.output_tokens", self._output_tokens)

    def mark_error(self, error_code: str | None = None) -> None:
        """Mark the span failed with a fixed allowlisted error category."""
        safe_code = sanitize_error_code(error_code or self._default_error_code)
        self._error_marked = True
        self._span.set_status(Status(StatusCode.ERROR, safe_code))


def _close_quietly(resource: Any) -> None:
    if resource is None:
        return
    close_fn = getattr(resource, "close", None)
    if callable(close_fn):
        try:
            close_fn()
        except Exception as exc:
            LOGGER.warning(json.dumps({
                "event": "workbench_telemetry_close_error",
                "error_type": type(exc).__name__,
            }))


class LabTelemetry:
    """Isolated, opt-in, metadata-only GenAI OpenTelemetry emitter for the Lab."""

    def __init__(
        self,
        *,
        enabled: bool = False,
        tracer: Any = None,
        provider: Any = None,
        credential: Any = None,
        skip_hosted_agent_spans: bool = False,
        meter_provider: Any = None,
    ):
        self._enabled = bool(enabled and tracer is not None)
        self._tracer = tracer if self._enabled else None
        self._provider = provider if self._enabled else None
        self._credential = credential if self._enabled else None
        self._skip_hosted_agent_spans = bool(skip_hosted_agent_spans)
        self._meter_provider = meter_provider if self._enabled else None
        self._runs_counter = self._reply_histogram = self._cost_histogram = None
        if self._meter_provider is not None:
            meter = self._meter_provider.get_meter(TRACER_NAME)
            self._runs_counter = meter.create_counter(
                "evaluate.runs", unit="{run}", description="Finished Lab evaluation runs.")
            self._reply_histogram = meter.create_histogram(
                "evaluate.reply.duration", unit="ms", description="Reply time of a finished Lab evaluation run.")
            self._cost_histogram = meter.create_histogram(
                "evaluate.cost.per_100_conversations", unit="USD",
                description="List-price cost per 100 conversations of a finished Lab evaluation run.")

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def skip_hosted_agent_spans(self) -> bool:
        return self._skip_hosted_agent_spans

    @classmethod
    def disabled(cls) -> LabTelemetry:
        """Return a zero-overhead disabled telemetry emitter."""
        return cls(enabled=False)

    @classmethod
    def from_span_processor(
        cls,
        span_processor: Any,
        *,
        skip_hosted_agent_spans: bool = False,
        service_name: str = SERVICE_NAME,
        metric_reader: Any = None,
    ) -> LabTelemetry:
        """Build an enabled isolated TracerProvider wired to a custom SpanProcessor (e.g., tests)."""
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider

        resource = Resource.create({"service.name": service_name})
        provider = TracerProvider(resource=resource)
        provider.add_span_processor(span_processor)
        meter_provider = None
        if metric_reader is not None:
            from opentelemetry.sdk.metrics import MeterProvider

            meter_provider = MeterProvider(resource=resource, metric_readers=[metric_reader])
        return cls(
            enabled=True,
            tracer=provider.get_tracer(TRACER_NAME),
            provider=provider,
            skip_hosted_agent_spans=skip_hosted_agent_spans,
            meter_provider=meter_provider,
        )

    @classmethod
    def from_env(cls) -> LabTelemetry:
        """Initialize Azure Monitor OTel telemetry only when APPLICATIONINSIGHTS_CONNECTION_STRING is set."""
        connection_string = (os.getenv("APPLICATIONINSIGHTS_CONNECTION_STRING") or "").strip()
        if not connection_string:
            return cls.disabled()

        skip_hosted = _parse_bool_env("WORKBENCH_TELEMETRY_SKIP_HOSTED_AGENT_SPANS")
        for key, value in PRIVACY_ENV_VARS.items():
            os.environ[key] = value

        credential = None
        provider = None
        try:
            from azure.identity import DefaultAzureCredential, ManagedIdentityCredential
            from azure.monitor.opentelemetry.exporter import AzureMonitorTraceExporter
            from opentelemetry.sdk.resources import Resource
            from opentelemetry.sdk.trace import TracerProvider
            from opentelemetry.sdk.trace.export import BatchSpanProcessor

            client_id = (os.getenv("AZURE_CLIENT_ID") or "").strip()
            if client_id:
                credential = ManagedIdentityCredential(client_id=client_id)
                auth_mode = "managed_identity"
            else:
                credential = DefaultAzureCredential()
                auth_mode = "default_azure_credential"

            exporter = AzureMonitorTraceExporter(
                connection_string=connection_string,
                credential=credential,
                disable_offline_storage=True,
            )
            provider = TracerProvider(resource=Resource.create({"service.name": SERVICE_NAME}))
            provider.add_span_processor(BatchSpanProcessor(exporter))
        except Exception as exc:
            if provider is not None:
                try:
                    provider.shutdown()
                except Exception as shutdown_exc:
                    LOGGER.warning(json.dumps({
                        "event": "workbench_telemetry_shutdown_error",
                        "error_type": type(shutdown_exc).__name__,
                    }))
            _close_quietly(credential)
            # Never log the connection string or raw exception text (which may echo it).
            LOGGER.warning(json.dumps({
                "event": "workbench_telemetry_init_failed",
                "error_type": type(exc).__name__,
            }))
            return cls.disabled()

        meter_provider = None
        try:
            from azure.monitor.opentelemetry.exporter import AzureMonitorMetricExporter
            from opentelemetry.sdk.metrics import MeterProvider
            from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
            from opentelemetry.sdk.resources import Resource

            metric_exporter = AzureMonitorMetricExporter(
                connection_string=connection_string,
                credential=credential,
                disable_offline_storage=True,
            )
            meter_provider = MeterProvider(
                resource=Resource.create({"service.name": SERVICE_NAME}),
                metric_readers=[PeriodicExportingMetricReader(metric_exporter)],
            )
        except Exception as exc:
            # Traces keep working without metrics.
            LOGGER.warning(json.dumps({
                "event": "workbench_telemetry_metrics_init_failed",
                "error_type": type(exc).__name__,
            }))

        LOGGER.info(json.dumps({
            "event": "workbench_telemetry_enabled",
            "service_name": SERVICE_NAME,
            "auth": auth_mode,
            "skip_hosted_agent_spans": skip_hosted,
        }))
        return cls(
            enabled=True,
            tracer=provider.get_tracer(TRACER_NAME),
            provider=provider,
            credential=credential,
            skip_hosted_agent_spans=skip_hosted,
            meter_provider=meter_provider,
        )

    @contextmanager
    def trace_agent_invocation(
        self,
        agent_name: str,
        agent_kind: str,
        routing_mode: str | None = None,
    ) -> Iterator[SpanRecorder | _NoOpRecorder]:
        """Emit an `invoke_agent` CLIENT span with strictly allowlisted metadata attributes."""
        safe_kind = sanitize_agent_kind(agent_kind)
        if not self._enabled or self._tracer is None:
            yield _NOOP_RECORDER
            return
        if self._skip_hosted_agent_spans and safe_kind == "hosted":
            yield _NOOP_RECORDER
            return

        safe_agent = sanitize_agent_name(agent_name)
        safe_routing = sanitize_routing_mode(routing_mode)
        attributes: dict[str, str] = {
            "gen_ai.operation.name": "invoke_agent",
            "gen_ai.agent.name": safe_agent,
            "obs.agent.kind": safe_kind,
        }
        if safe_routing is not None:
            attributes["obs.routing.mode"] = safe_routing

        with self._tracer.start_as_current_span(
            f"invoke_agent {safe_agent}",
            kind=SpanKind.CLIENT,
            attributes=attributes,
            record_exception=False,
            set_status_on_exception=False,
        ) as span:
            recorder = SpanRecorder(span, default_error_code="error")
            try:
                yield recorder
            except Exception as exc:
                if not recorder._error_marked:
                    recorder.mark_error(classify_exception_code(exc))
                raise

    @contextmanager
    def trace_tool_execution(
        self,
        tool_name: str,
        agent_name: str,
        *,
        allowed_tools: Collection[str] | None = None,
    ) -> Iterator[SpanRecorder | _NoOpRecorder]:
        """Emit an `execute_tool` INTERNAL span with strictly allowlisted tool & agent names."""
        if not self._enabled or self._tracer is None:
            yield _NOOP_RECORDER
            return

        safe_tool = sanitize_tool_name(tool_name, allowed_tools=allowed_tools)
        safe_agent = sanitize_mcp_agent_name(agent_name)
        attributes: dict[str, str] = {
            "gen_ai.operation.name": "execute_tool",
            "gen_ai.tool.name": safe_tool,
            "gen_ai.agent.name": safe_agent,
        }

        with self._tracer.start_as_current_span(
            f"execute_tool {safe_tool}",
            kind=SpanKind.INTERNAL,
            attributes=attributes,
            record_exception=False,
            set_status_on_exception=False,
        ) as span:
            recorder = SpanRecorder(span, default_error_code="tool_failed")
            try:
                yield recorder
            except Exception:
                if not recorder._error_marked:
                    recorder.mark_error("tool_failed")
                raise

    def record_evaluation_run(
        self,
        *,
        run_id: Any,
        agent: Any,
        test_set: Any,
        cases: Any,
        pass_rate: Any,
        typical_reply_ms: Any,
        slow_reply_ms: Any,
        cost_per_100: Any,
        blocked: Any,
        finished_at: Any,
        outcome: Any,
    ) -> None:
        """Emit one metadata-only `evaluate.run.completed` span and the run's metrics.

        Only the fixed fields below are accepted, each checked against a strict shape, so no prompt, reply,
        custom question or person can reach telemetry. A value that doesn't fit is left out, never guessed.
        """
        safe_run = sanitize_run_id(run_id)
        if not self._enabled or self._tracer is None or safe_run is None:
            return
        safe_agent = sanitize_agent_name(agent)
        safe_test_set = sanitize_test_set_id(test_set)
        safe_outcome = sanitize_run_outcome(outcome)
        values = {
            "evaluate.cases": _safe_count(cases),
            "evaluate.pass_rate": _safe_number(pass_rate, 1.0),
            "evaluate.reply.typical_ms": _safe_number(typical_reply_ms, 1e9),
            "evaluate.reply.slow_ms": _safe_number(slow_reply_ms, 1e9),
            "evaluate.cost_per_100_usd": _safe_number(cost_per_100, 1e9),
            "evaluate.blocked": _safe_count(blocked),
            "evaluate.finished_at": _safe_time(finished_at),
        }
        attributes: dict[str, Any] = {
            "evaluate.run.id": safe_run,
            "gen_ai.agent.name": safe_agent,
            "evaluate.test_set.id": safe_test_set,
            "evaluate.run.outcome": safe_outcome,
            **{key: value for key, value in values.items() if value is not None},
        }
        try:
            with self._tracer.start_as_current_span(
                EVALUATION_RUN_EVENT,
                kind=SpanKind.INTERNAL,
                attributes=attributes,
                record_exception=False,
                set_status_on_exception=False,
            ):
                pass
            labels = {
                "gen_ai.agent.name": safe_agent,
                "evaluate.test_set.id": safe_test_set,
                "evaluate.run.outcome": safe_outcome,
            }
            if self._runs_counter is not None:
                self._runs_counter.add(1, labels)
            for kind, key in (("typical", "evaluate.reply.typical_ms"), ("slow", "evaluate.reply.slow_ms")):
                if self._reply_histogram is not None and values[key] is not None:
                    self._reply_histogram.record(values[key], {**labels, "evaluate.reply.kind": kind})
            if self._cost_histogram is not None and values["evaluate.cost_per_100_usd"] is not None:
                self._cost_histogram.record(values["evaluate.cost_per_100_usd"], labels)
        except Exception as exc:
            LOGGER.warning(json.dumps({
                "event": "workbench_telemetry_evaluation_error",
                "error_type": type(exc).__name__,
            }))

    def shutdown(self) -> None:
        """Flush and shut down the isolated TracerProvider and owned credential."""
        provider = self._provider
        meter_provider = self._meter_provider
        credential = self._credential
        self._provider = None
        self._meter_provider = None
        self._runs_counter = self._reply_histogram = self._cost_histogram = None
        self._credential = None
        self._tracer = None
        self._enabled = False

        if meter_provider is not None:
            try:
                meter_provider.shutdown()
            except Exception as exc:
                LOGGER.warning(json.dumps({
                    "event": "workbench_telemetry_shutdown_error",
                    "error_type": type(exc).__name__,
                }))

        if provider is not None:
            try:
                provider.force_flush()
            except Exception as exc:
                LOGGER.warning(json.dumps({
                    "event": "workbench_telemetry_flush_error",
                    "error_type": type(exc).__name__,
                }))
            try:
                provider.shutdown()
            except Exception as exc:
                LOGGER.warning(json.dumps({
                    "event": "workbench_telemetry_shutdown_error",
                    "error_type": type(exc).__name__,
                }))
        _close_quietly(credential)
