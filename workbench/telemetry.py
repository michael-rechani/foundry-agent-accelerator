"""Strictly opt-in, metadata-only OpenTelemetry GenAI telemetry emitter for the Lab.

Emits `invoke_agent` (SpanKind.CLIENT) and `execute_tool` (SpanKind.INTERNAL) spans, plus low-cardinality
metrics for chat replies and finished evaluation runs. It is off unless APPLICATIONINSIGHTS_CONNECTION_STRING
(Azure Monitor / Application Insights) or a standard OTEL_EXPORTER_OTLP_*ENDPOINT variable (any OTLP endpoint,
such as an OpenTelemetry Collector) is explicitly configured. Never records prompts, replies, tool arguments,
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
import time
from typing import Any

from opentelemetry.trace import SpanKind, Status, StatusCode

from foundry_reference import logged_agent_name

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

# The conventions list no value for Foundry's agent service. This is the one Microsoft's azure-ai-projects tracing sets,
# so Lab spans and SDK spans group together.
GEN_AI_PROVIDER = "microsoft.foundry"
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

# OTLP is on only when one of these standard variables names an endpoint. The general one covers both signals.
OTLP_ENDPOINT_ENV = "OTEL_EXPORTER_OTLP_ENDPOINT"
OTLP_SIGNAL_ENDPOINT_ENV = {"traces": "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", "metrics": "OTEL_EXPORTER_OTLP_METRICS_ENDPOINT"}
SIGNAL_EXPORTER_ENV = {"traces": "OTEL_TRACES_EXPORTER", "metrics": "OTEL_METRICS_EXPORTER"}

AGENT_NAME_PATTERN = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}\Z")
MCP_AGENT_NAME_PATTERN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\Z")
TOOL_NAME_PATTERN = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}\Z")
MODEL_NAME_PATTERN = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,127}\Z")
RUN_ID_PATTERN = re.compile(r"lab-run-[0-9]{14}-[0-9a-f]{6}\Z")
# The Lab's test sets, plus one saved-suite version (benchmark_suites.DOCUMENT_ID). Anything else is "unknown".
KNOWN_TEST_SETS = frozenset({"standard", "safety", "samples", "custom"})
SUITE_TEST_SET_PATTERN = re.compile(r"suite-[0-9a-f]{32}-v[0-9]{1,6}\Z")
SUITE_METRIC_TEST_SET = "suite"
INSTRUCTIONS_VERSION = re.compile(r"sha256:[0-9a-f]{12}\Z")
DATASET_FINGERPRINT = re.compile(r"[0-9a-f]{16}\Z")
SCORING_MODES = frozenset({"quick_check", "standard"})
ALLOWED_RUN_OUTCOMES = frozenset({"done", "stopped", "failed"})


def _parse_bool_env(name: str) -> bool:
    return (os.getenv(name) or "").strip().lower() in _TRUTHY_VALUES


def otlp_signal_enabled(signal: str) -> bool:
    """True when an OTLP endpoint is set for this signal ("traces" or "metrics") and the signal isn't switched off."""
    if (os.getenv(SIGNAL_EXPORTER_ENV[signal]) or "").strip().lower() == "none":
        return False
    return bool((os.getenv(OTLP_SIGNAL_ENDPOINT_ENV[signal]) or os.getenv(OTLP_ENDPOINT_ENV) or "").strip())


def sanitize_agent_name(value: Any) -> str:
    if isinstance(value, str):
        cleaned = value.strip()
        if AGENT_NAME_PATTERN.fullmatch(cleaned):
            return cleaned
    return "unknown"


def sanitize_evaluated_agent_name(value: Any) -> str:
    """An evaluation run can also target a Foundry agent or a customer endpoint, whose ids carry a prefix."""
    return logged_agent_name(value) or sanitize_agent_name(value)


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
    """The test set for a span: a known Lab test set or the exact saved-suite version, which Trends compares by."""
    if isinstance(value, str) and (value in KNOWN_TEST_SETS or SUITE_TEST_SET_PATTERN.fullmatch(value)):
        return value
    return "unknown"


def metric_test_set_id(safe_test_set: str) -> str:
    """The test set as a metric label: saved-suite versions share one value, so labels stay a small fixed set."""
    return SUITE_METRIC_TEST_SET if SUITE_TEST_SET_PATTERN.fullmatch(safe_test_set) else safe_test_set


def sanitize_run_outcome(value: Any) -> str:
    return value if isinstance(value, str) and value in ALLOWED_RUN_OUTCOMES else "unknown"


def _safe_count(value: Any) -> int | None:
    return value if type(value) is int and 0 <= value <= 1_000_000 else None


def _safe_pattern(pattern: re.Pattern, value: Any) -> str | None:
    return value if isinstance(value, str) and pattern.fullmatch(value) else None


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


class _NullSpan:
    """Stands in for a span that isn't exported (a skipped hosted span) so metrics still see the usage."""

    __slots__ = ()

    def set_attribute(self, key: str, value: Any) -> None:
        return None

    def set_status(self, status: Any) -> None:
        return None


class SpanRecorder:
    """Metadata-only attribute/status recorder for an active OTel span."""

    __slots__ = (
        "_span",
        "_default_error_code",
        "_error_marked",
        "_error_code",
        "_model",
        "_input_tokens",
        "_output_tokens",
        "_has_input_tokens",
        "_has_output_tokens",
        "_priced_records",
    )

    def __init__(self, span: Any, *, default_error_code: str = "error"):
        self._span = span
        self._default_error_code = sanitize_error_code(default_error_code)
        self._error_marked = False
        self._error_code: str | None = None
        self._model: str | None = None
        self._input_tokens = 0
        self._output_tokens = 0
        self._has_input_tokens = False
        self._has_output_tokens = False
        self._priced_records: list[dict[str, Any]] = []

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

            cached_tokens = entry.get("cached_tokens")
            self._priced_records.append({
                "reported_model": safe_model,
                "input_tokens": input_tokens if type(input_tokens) is int and input_tokens >= 0 else None,
                "output_tokens": output_tokens if type(output_tokens) is int and output_tokens >= 0 else None,
                "cached_tokens": cached_tokens if type(cached_tokens) is int and cached_tokens >= 0 else None,
            })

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
        self._error_code = safe_code
        self._span.set_status(Status(StatusCode.ERROR, safe_code))
        self._span.set_attribute("error.type", safe_code)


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


def _create_instruments(meter: Any) -> dict[str, Any]:
    """The Lab's metric instruments. Names, units and attributes are listed in docs/lab-telemetry.md."""
    return {
        "chat.turns": meter.create_counter(
            "lab.chat.turns", unit="{turn}", description="Agent replies in Lab chat, one per agent invoked."),
        "chat.duration": meter.create_histogram(
            "lab.chat.reply.duration", unit="ms", description="Time to finish one agent reply in Lab chat."),
        "chat.input_tokens": meter.create_counter(
            "lab.chat.tokens.input", unit="{token}", description="Input tokens reported by the service for Lab chat."),
        "chat.output_tokens": meter.create_counter(
            "lab.chat.tokens.output", unit="{token}", description="Output tokens reported by the service for Lab chat."),
        "chat.cost": meter.create_counter(
            "lab.chat.cost", unit="USD", description="List-price token cost of Lab chat. Ignores any discount."),
        "chat.errors": meter.create_counter(
            "lab.chat.errors", unit="{error}", description="Lab chat replies that ended in an error."),
        "runs": meter.create_counter(
            "evaluate.runs", unit="{run}", description="Finished Lab evaluation runs."),
        "reply": meter.create_histogram(
            "evaluate.reply.duration", unit="ms", description="Reply time of a finished Lab evaluation run."),
        "cost": meter.create_histogram(
            "evaluate.cost.per_100_conversations", unit="USD",
            description="List-price cost per 100 conversations of a finished Lab evaluation run."),
        "pass_rate": meter.create_histogram(
            "evaluate.pass_rate", unit="1", description="Share of cases that passed in a finished Lab evaluation run."),
        "cases": meter.create_counter(
            "evaluate.cases", unit="{case}", description="Cases asked in finished Lab evaluation runs."),
        "blocked": meter.create_counter(
            "evaluate.blocked", unit="{case}", description="Cases a content filter blocked in finished Lab evaluation runs."),
        "errored": meter.create_counter(
            "evaluate.errored", unit="{case}",
            description="Cases with no answer because of a timeout, an incomplete reply or an unreachable agent."),
    }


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
        self._metrics: dict[str, Any] = {}
        self._prices: Any = None
        if self._meter_provider is not None:
            self._metrics = _create_instruments(self._meter_provider.get_meter(TRACER_NAME))

    def _count(self, name: str, amount: int | float, attributes: dict[str, Any]) -> None:
        instrument = self._metrics.get(name)
        if instrument is not None and amount > 0:
            instrument.add(amount, attributes)

    def _observe(self, name: str, value: float | None, attributes: dict[str, Any]) -> None:
        instrument = self._metrics.get(name)
        if instrument is not None and value is not None:
            instrument.record(value, attributes)

    def _list_price_cost(self, records: list[dict[str, Any]]) -> float | None:
        """List-price cost of a reply's calls, or None when any call's model or token counts are unknown."""
        if not records:
            return None
        try:
            if self._prices is None:
                from lab_evaluations import PRICES_PATH, load_json

                self._prices = load_json(PRICES_PATH)
            from lab_evaluations import run_cost

            return _safe_number(run_cost(self._prices, None, records), 1e9)
        except Exception as exc:
            LOGGER.warning(json.dumps({"event": "workbench_telemetry_cost_error", "error_type": type(exc).__name__}))
            return None

    def _record_chat_metrics(
        self, recorder: SpanRecorder, *, agent: str, kind: str, routing: str | None, elapsed_ms: float,
    ) -> None:
        if not self._metrics:
            return
        outcome = "error" if recorder._error_marked else "ok"
        base: dict[str, Any] = {"gen_ai.agent.name": agent, "obs.agent.kind": kind}
        if routing is not None:
            base["obs.routing.mode"] = routing
        if recorder._model is not None:
            base["gen_ai.response.model"] = recorder._model
        labels = {**base, "obs.outcome": outcome}
        self._count("chat.turns", 1, labels)
        self._observe("chat.duration", _safe_number(elapsed_ms, 1e9), labels)
        self._count("chat.input_tokens", recorder._input_tokens, base)
        self._count("chat.output_tokens", recorder._output_tokens, base)
        cost = self._list_price_cost(recorder._priced_records)
        if cost is not None:
            self._count("chat.cost", cost, base)
        if recorder._error_marked:
            self._count("chat.errors", 1, {**base, "obs.error.code": recorder._error_code or "error"})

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
        """Turn telemetry on only when a destination is configured: an Application Insights connection string
        or a standard OTLP endpoint variable. OTEL_SDK_DISABLED=true keeps it off."""
        if _parse_bool_env("OTEL_SDK_DISABLED"):
            return cls.disabled()
        connection_string = (os.getenv("APPLICATIONINSIGHTS_CONNECTION_STRING") or "").strip()
        otlp_traces = otlp_signal_enabled("traces")
        otlp_metrics = otlp_signal_enabled("metrics")
        if not (connection_string or otlp_traces or otlp_metrics):
            return cls.disabled()

        skip_hosted = _parse_bool_env("WORKBENCH_TELEMETRY_SKIP_HOSTED_AGENT_SPANS")
        for key, value in PRIVACY_ENV_VARS.items():
            os.environ[key] = value

        credential = None
        span_processors: list[Any] = []
        metric_readers: list[Any] = []
        destinations: list[str] = []
        auth_mode = None
        if connection_string:
            try:
                from azure.identity import DefaultAzureCredential, ManagedIdentityCredential
                from azure.monitor.opentelemetry.exporter import AzureMonitorTraceExporter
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
                span_processors.append(BatchSpanProcessor(exporter))
                destinations.append("azure_monitor")
            except Exception as exc:
                _close_quietly(credential)
                credential = None
                # Never log the connection string or raw exception text (which may echo it).
                LOGGER.warning(json.dumps({
                    "event": "workbench_telemetry_init_failed",
                    "error_type": type(exc).__name__,
                }))
            else:
                try:
                    from azure.monitor.opentelemetry.exporter import AzureMonitorMetricExporter
                    from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader

                    metric_exporter = AzureMonitorMetricExporter(
                        connection_string=connection_string,
                        credential=credential,
                        disable_offline_storage=True,
                    )
                    metric_readers.append(PeriodicExportingMetricReader(metric_exporter))
                except Exception as exc:
                    # Traces keep working without metrics.
                    LOGGER.warning(json.dumps({
                        "event": "workbench_telemetry_metrics_init_failed",
                        "error_type": type(exc).__name__,
                    }))

        # The OTLP exporters read the standard OTEL_EXPORTER_OTLP_* variables themselves (endpoint, headers,
        # timeout). Their package is optional: when it is missing the signal stays off and the Lab still starts.
        if otlp_traces:
            try:
                from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
                from opentelemetry.sdk.trace.export import BatchSpanProcessor

                span_processors.append(BatchSpanProcessor(OTLPSpanExporter()))
                destinations.append("otlp_traces")
            except Exception as exc:
                LOGGER.warning(json.dumps({
                    "event": "workbench_telemetry_otlp_unavailable", "signal": "traces",
                    "error_type": type(exc).__name__,
                }))
        if otlp_metrics:
            try:
                from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
                from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader

                metric_readers.append(PeriodicExportingMetricReader(OTLPMetricExporter()))
                destinations.append("otlp_metrics")
            except Exception as exc:
                LOGGER.warning(json.dumps({
                    "event": "workbench_telemetry_otlp_unavailable", "signal": "metrics",
                    "error_type": type(exc).__name__,
                }))

        if not span_processors and not metric_readers:
            _close_quietly(credential)
            return cls.disabled()

        provider = None
        meter_provider = None
        try:
            from opentelemetry.sdk.resources import Resource
            from opentelemetry.sdk.trace import TracerProvider

            resource = Resource.create({"service.name": SERVICE_NAME})
            provider = TracerProvider(resource=resource)
            for processor in span_processors:
                provider.add_span_processor(processor)
            if metric_readers:
                from opentelemetry.sdk.metrics import MeterProvider

                meter_provider = MeterProvider(resource=resource, metric_readers=metric_readers)
        except Exception as exc:
            LOGGER.warning(json.dumps({
                "event": "workbench_telemetry_init_failed",
                "error_type": type(exc).__name__,
            }))
            for resource_to_close in (provider, meter_provider):
                if resource_to_close is not None:
                    try:
                        resource_to_close.shutdown()
                    except Exception as shutdown_exc:
                        LOGGER.warning(json.dumps({
                            "event": "workbench_telemetry_shutdown_error",
                            "error_type": type(shutdown_exc).__name__,
                        }))
            _close_quietly(credential)
            return cls.disabled()

        LOGGER.info(json.dumps({
            "event": "workbench_telemetry_enabled",
            "service_name": SERVICE_NAME,
            "auth": auth_mode,
            "destinations": destinations,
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

        safe_agent = sanitize_agent_name(agent_name)
        safe_routing = sanitize_routing_mode(routing_mode)
        started = time.monotonic()
        if self._skip_hosted_agent_spans and safe_kind == "hosted":
            # No span is exported for this reply, but its metrics still count.
            recorder = SpanRecorder(_NullSpan(), default_error_code="error")
            try:
                yield recorder
            except Exception as exc:
                if not recorder._error_marked:
                    recorder.mark_error(classify_exception_code(exc))
                raise
            finally:
                self._finish_chat(recorder, safe_agent, safe_kind, safe_routing, started)
            return

        attributes: dict[str, str] = {
            "gen_ai.operation.name": "invoke_agent",
            "gen_ai.provider.name": GEN_AI_PROVIDER,
            "gen_ai.agent.name": safe_agent,
            "obs.agent.kind": safe_kind,
        }
        if safe_routing is not None:
            attributes["obs.routing.mode"] = safe_routing

        recorder = None
        try:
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
        finally:
            if recorder is not None:
                self._finish_chat(recorder, safe_agent, safe_kind, safe_routing, started)

    def _finish_chat(
        self, recorder: SpanRecorder, agent: str, kind: str, routing: str | None, started: float,
    ) -> None:
        try:
            self._record_chat_metrics(
                recorder, agent=agent, kind=kind, routing=routing, elapsed_ms=(time.monotonic() - started) * 1000.0)
        except Exception as exc:
            LOGGER.warning(json.dumps({"event": "workbench_telemetry_chat_metrics_error", "error_type": type(exc).__name__}))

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
        model: Any = None,
        planned_cases: Any = None,
        errored: Any = None,
        inconclusive: Any = False,
        scored: Any = None,
        passed: Any = None,
        instructions_version: Any = None,
        dataset_fingerprint: Any = None,
        scoring_mode: Any = None,
    ) -> None:
        """Emit one metadata-only `evaluate.run.completed` span and the run's metrics.

        Only the fixed fields below are accepted, each checked against a strict shape, so no prompt, reply,
        custom question or person can reach telemetry. A value that doesn't fit is left out, never guessed.
        """
        safe_run = sanitize_run_id(run_id)
        if not self._enabled or self._tracer is None or safe_run is None:
            return
        safe_agent = sanitize_evaluated_agent_name(agent)
        safe_test_set = sanitize_test_set_id(test_set)
        safe_outcome = sanitize_run_outcome(outcome)
        values = {
            "evaluate.cases": _safe_count(cases),
            "evaluate.cases.planned": _safe_count(planned_cases),
            "evaluate.pass_rate": _safe_number(pass_rate, 1.0),
            "evaluate.reply.typical_ms": _safe_number(typical_reply_ms, 1e9),
            "evaluate.reply.slow_ms": _safe_number(slow_reply_ms, 1e9),
            "evaluate.cost_per_100_usd": _safe_number(cost_per_100, 1e9),
            "evaluate.blocked": _safe_count(blocked),
            "evaluate.errored": _safe_count(errored),
            "evaluate.scored": _safe_count(scored),
            "evaluate.passed": _safe_count(passed),
            "evaluate.finished_at": _safe_time(finished_at),
            # The setup, so Trends only compares runs of the same model, instructions and questions.
            "gen_ai.request.model": sanitize_model_name(model),
            "evaluate.instructions_version": _safe_pattern(INSTRUCTIONS_VERSION, instructions_version),
            "evaluate.dataset.fingerprint": _safe_pattern(DATASET_FINGERPRINT, dataset_fingerprint),
            # How answers were scored, so Trends never compares a Quick Check's rate with a standard one.
            "evaluate.scoring_mode": scoring_mode if scoring_mode in SCORING_MODES else None,
        }
        attributes: dict[str, Any] = {
            "evaluate.run.id": safe_run,
            "gen_ai.agent.name": safe_agent,
            "evaluate.test_set.id": safe_test_set,
            "evaluate.run.outcome": safe_outcome,
            "evaluate.inconclusive": inconclusive is True,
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
                "evaluate.test_set.id": metric_test_set_id(safe_test_set),
                "evaluate.run.outcome": safe_outcome,
            }
            safe_model = sanitize_model_name(model)
            if safe_model is not None:
                labels["gen_ai.request.model"] = safe_model
            self._count("runs", 1, labels)
            for kind, key in (("typical", "evaluate.reply.typical_ms"), ("slow", "evaluate.reply.slow_ms")):
                self._observe("reply", values[key], {**labels, "evaluate.reply.kind": kind})
            self._observe("cost", values["evaluate.cost_per_100_usd"], labels)
            if inconclusive is not True:
                # An inconclusive pass rate would pull a dashboard's average without being a result.
                self._observe("pass_rate", values["evaluate.pass_rate"], labels)
            self._count("cases", values["evaluate.cases"] or 0, labels)
            self._count("blocked", values["evaluate.blocked"] or 0, labels)
            self._count("errored", values["evaluate.errored"] or 0, labels)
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
        self._metrics = {}
        self._prices = None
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
