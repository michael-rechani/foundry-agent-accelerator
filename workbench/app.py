import asyncio
import base64
import json
import logging
import math
import os
import re
import time
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse
from uuid import UUID, uuid4

from fastapi import FastAPI, Request, Response, WebSocket
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.background import BackgroundTask
from starlette.middleware.gzip import GZipMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from history import CosmosHistory, history_router
from design_loop import DesignLoop
from document_extract import (
    DocumentExtractionError,
    MAX_JSON_BODY_BYTES,
    MAX_MULTIPART_BODY_BYTES,
    extract_document_text,
    parse_json_file,
    parse_multipart_file,
)
from agent_availability import AgentAvailability
from agent_bundle import AgentBundles
from agent_creation import CREATED_ID, AgentCreations, CreationSettings
from agent_runtime.demo_tools import PROMPT_ONLY_ID
from agent_runtime.main import demo_policy
from agent_runtime.router_context import log_lab_routing
from agent_runtime.mcp_client import (
    AI_GATEWAY_DEFAULT_SCOPE,
    build_async_bearer_token_provider,
    validate_ai_gateway_openai_base_url,
    validate_token_scope,
)
from agent_scorecards import SCORECARDS
from agent_templates import TEMPLATES
from entra_auth import EntraAuthSettings
from intent_router import (
    AUTO_AGENT_ID, DEFAULT_TRIAGE_ROUTER_MODELS, MAX_TRIAGE_TIMEOUT_SECONDS, MIN_TRIAGE_TIMEOUT_SECONDS,
    TRIAGE_MAX_OUTPUT_TOKENS, TRIAGE_PIN_COOLDOWN_SECONDS, TRIAGE_TIMEOUT_SECONDS, auto_route_config,
    auto_route_enabled, classify_and_route, eligible_specialists, fallback_target,
    parse_triage_router_models, triage_router_options,
)
from library_rules import DEPLOYMENT_NAME
from experiments_api import experiments_router
from lab_evaluations import (
    DEFAULT_RUN_CAP_USD,
    RUNS_COSMOS_ENV,
    CosmosEvaluationRuns,
    EvaluationTurnFailed,
    LabEvaluations,
    parse_run_cap,
    validate_run_cap,
)
from library_preview import (
    PREVIEW_AGENT, PREVIEW_ID, StreamTooLargeError, consume_response_stream, model_observation,
    preview_agent, run_preview, summarize_usage, usage_record,
)
from model_budget import ModelBudgetWait, ModelBudgets, estimate_input_tokens, measured_answer_tokens, validate_model_limits
from mcp_tools import MCPToolPlane, default_mcp_tool_plane, mcp_router
from recorded_answers import recorded_answers_router
from request_guard import (
    BodyReadTimeout, ContentFilterBlocked, MAX_REQUEST_BYTES, RateGate, RequestRejected, api_error, failure_fields,
    is_content_filter_error, read_bounded_body, read_json_body, record_request_failure, request_allowed,
    response_content_filtered,
)
from telemetry import LabTelemetry
from tool_receipts import execution_receipts, extract_sources, merge_sources
from usage_limits import (
    DEFAULT_TURNS_PER_CALLER_PER_DAY, DEFAULT_TURNS_PER_LAB_PER_DAY, PAUSED_CODE, Denial, UsageLimits, caller_key,
    parse_daily_limit, validate_daily_limit,
)
from voice_live import DEFAULT_API_VERSION, VoiceLiveService


ROOT = Path(__file__).resolve().parent
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_-]{0,63}\Z")
LOGGER = logging.getLogger("uvicorn.error")
MAX_CHARACTERS = 60000
MAX_HISTORY_TURNS = 10
MAX_REUSED_SESSIONS = 512
# Idle time the Lab keeps a hosted session for, counted from its last use. It stays 5 minutes under the 30-minute
# session idle timeout the agents are published with, so the Lab never hands out a session Foundry already reclaimed.
DEFAULT_SESSION_REUSE_SECONDS = 25 * 60
WARM_TIMEOUT_SECONDS = 20
WARM_JOIN_SECONDS = 6
SESSION_DELETE_TIMEOUT_SECONDS = 5
MAX_WARMING_SESSIONS = 8
WARM_READY_STATES = {"active", "idle"}
# A new session can't fix these: sign-in and permission errors, timeouts, and rate limits.
SESSION_RETRY_EXCLUDED_STATUSES = {401, 403, 408, 429, 504}
REPLY_BULLET = re.compile(r"^[ \t]*[-*+][ \t]+(\S[^\r\n]*)", re.MULTILINE)
FOUNDRY_SCOPE = "https://ai.azure.com/.default"
THREAD = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}\Z")
HISTORY_TIMEOUT_MS = 45000
FOUNDRY_PROJECT_ID = re.compile(
    r"/subscriptions/([0-9a-fA-F-]{36})/resourceGroups/([A-Za-z0-9._()-]{1,90})"
    r"/providers/Microsoft\.CognitiveServices/accounts/([A-Za-z0-9-]{2,64})/projects/([A-Za-z0-9_-]{1,64})\Z")
# `Referrer-Policy: same-origin` preserves cross-origin privacy while supplying the same-origin
# Referer header required by Azure Container Apps EasyAuth CSRF checks on cookie-backed writes.
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff", "Referrer-Policy": "same-origin", "X-Frame-Options": "DENY",
    "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
}


def cache_policy(path, status):
    if status not in (200, 304):
        return "no-store"
    if re.fullmatch(r"/assets/[^/]+-[A-Za-z0-9_-]{8,}\.(?:js|css|woff2?|png|svg|webp)", path):
        return "public, max-age=31536000, immutable"
    return "no-cache" if path in {"/", "/index.html"} else "no-store"


def parse_benchmark_models(raw):
    """Parse an optional comma-separated WORKBENCH_BENCHMARK_MODELS operator allowlist."""
    if not raw or not raw.strip():
        return ()
    models, seen = [], set()
    for part in raw.split(","):
        candidate = part.strip()
        if not candidate:
            continue
        if not DEPLOYMENT_NAME.fullmatch(candidate):
            raise ValueError("WORKBENCH_BENCHMARK_MODELS must contain comma-separated model deployment names")
        if candidate not in seen:
            seen.add(candidate)
            models.append(candidate)
    return tuple(models)


def is_valid_observability_url(value):
    """Return True only for a clean https:// URL with a host and no embedded credentials."""
    if not isinstance(value, str) or not value or len(value) > 2048:
        return False
    if value != value.strip() or any(ord(ch) < 32 or ord(ch) == 127 or ch.isspace() for ch in value):
        return False
    if not value.lower().startswith("https://"):
        return False
    parsed = urlparse(value)
    try:
        port = parsed.port
    except ValueError:
        return False
    return (
        parsed.scheme == "https"
        and bool(parsed.hostname)
        and "\\" not in parsed.netloc
        and not parsed.username
        and not parsed.password
        and (port is None or 1 <= port <= 65535)
    )


def parse_observability_url(raw):
    """Parse optional WORKBENCH_OBSERVABILITY_URL, ignoring invalid or non-https values."""
    if not isinstance(raw, str):
        return None
    candidate = raw.strip()
    if not candidate:
        return None
    if is_valid_observability_url(candidate):
        return candidate
    LOGGER.warning(json.dumps({"event": "workbench_invalid_observability_url"}))
    return None


DEFAULT_VISIBLE_AGENTS = (
    "customer-support-escalation",
    "finance-contract-control",
    "document-intake",
    "purchasing-order-assistant",
)


@dataclass(frozen=True)
class Settings:
    mode: str
    endpoint: str
    hosts: tuple[str, ...]
    origins: tuple[str, ...]
    agents_path: Path = ROOT / "agents.json"
    timeout: float = 180
    visible_agents: tuple[str, ...] = DEFAULT_VISIBLE_AGENTS
    default_agent: str | None = None
    title: str = "Foundry Agent Lab"
    creation: CreationSettings = field(default_factory=CreationSettings)
    entra_auth: EntraAuthSettings = field(default_factory=EntraAuthSettings)
    session_reuse_seconds: float = DEFAULT_SESSION_REUSE_SECONDS
    session_warm: bool = True
    library_preview: bool = True
    unfinished_agents: bool = False
    budget_alerts: bool = False
    foundry_project_id: str = ""
    model_limits: dict = field(default_factory=dict)
    prebuilt_agent_models: dict[str, str] = field(default_factory=dict)
    extra_benchmark_models: tuple[str, ...] = ()
    triage_model: str = ""
    triage_router_models: tuple[str, ...] = DEFAULT_TRIAGE_ROUTER_MODELS
    triage_timeout: float = TRIAGE_TIMEOUT_SECONDS
    voice_live_enabled: bool = False
    voice_studio_enabled: bool = True
    voice_live_model: str = ""
    voice_live_api_version: str = DEFAULT_API_VERSION
    knowledge_search_endpoint: str = ""
    knowledge_search_index: str = "policy-guidance"
    knowledge_search_restricted_index: str = ""
    document_assistant_web_search_enabled: bool = False
    document_assistant_web_search_allowed_domains: tuple[str, ...] = ()
    mcp_token_sha256: str = ""
    ai_gateway_openai_base_url: str = ""
    ai_gateway_token_scope: str = ""
    observability_url: str | None = None
    daily_turns_per_caller: int = DEFAULT_TURNS_PER_CALLER_PER_DAY
    daily_turns_per_lab: int = DEFAULT_TURNS_PER_LAB_PER_DAY
    paused: bool = False
    lab_evaluations_enabled: bool = False
    lab_evaluation_cap_usd: float = DEFAULT_RUN_CAP_USD
    lab_evaluation_runs_dir: str = ""

    @classmethod
    def from_env(cls):
        mode = os.getenv("WORKBENCH_MODE", "preview")
        endpoint = os.getenv("FOUNDRY_PROJECT_ENDPOINT", "")
        hosts = tuple(filter(None, os.getenv("WORKBENCH_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")))
        origins = tuple(filter(None, os.getenv("WORKBENCH_ORIGINS", "http://127.0.0.1:8080,http://localhost:8080").split(",")))
        visible_agents = tuple(
            filter(None, os.getenv("WORKBENCH_VISIBLE_AGENTS", ",".join(DEFAULT_VISIBLE_AGENTS)).split(","))
        )
        library_preview = os.getenv("WORKBENCH_LIBRARY_PREVIEW_ENABLED", "true")
        if library_preview not in {"true", "false"}:
            raise ValueError("WORKBENCH_LIBRARY_PREVIEW_ENABLED must be true or false")
        session_warm = os.getenv("WORKBENCH_SESSION_WARM_ENABLED", "true")
        if session_warm not in {"true", "false"}:
            raise ValueError("WORKBENCH_SESSION_WARM_ENABLED must be true or false")
        unfinished_agents = os.getenv("WORKBENCH_UNFINISHED_AGENTS_ENABLED", "false")
        if unfinished_agents not in {"true", "false"}:
            raise ValueError("WORKBENCH_UNFINISHED_AGENTS_ENABLED must be true or false")
        budget_alerts = os.getenv("WORKBENCH_BUDGET_ALERTS_ENABLED", "false")
        if budget_alerts not in {"true", "false"}:
            raise ValueError("WORKBENCH_BUDGET_ALERTS_ENABLED must be true or false")
        try:
            model_limits = json.loads(os.getenv("WORKBENCH_MODEL_LIMITS") or "{}")
        except json.JSONDecodeError as problem:
            raise ValueError("WORKBENCH_MODEL_LIMITS must be a JSON object") from problem
        try:
            prebuilt_agent_models = json.loads(os.getenv("WORKBENCH_PREBUILT_AGENT_MODELS") or "{}")
        except json.JSONDecodeError as problem:
            raise ValueError("WORKBENCH_PREBUILT_AGENT_MODELS must be a JSON object") from problem
        extra_benchmark_models = parse_benchmark_models(os.getenv("WORKBENCH_BENCHMARK_MODELS", ""))
        triage_model = os.getenv("WORKBENCH_TRIAGE_MODEL", "").strip()
        triage_router_models = parse_triage_router_models(os.environ.get("WORKBENCH_TRIAGE_ROUTER_MODELS"))
        triage_timeout_raw = os.getenv("WORKBENCH_TRIAGE_TIMEOUT_SECONDS", "").strip()
        if triage_timeout_raw:
            try:
                triage_timeout = float(triage_timeout_raw)
            except ValueError as problem:
                raise ValueError("WORKBENCH_TRIAGE_TIMEOUT_SECONDS must be between 1 and 60 seconds") from problem
        else:
            triage_timeout = TRIAGE_TIMEOUT_SECONDS
        voice_live_raw = os.getenv("WORKBENCH_VOICE_LIVE_ENABLED")
        if voice_live_raw is not None and voice_live_raw not in {"true", "false"}:
            raise ValueError("WORKBENCH_VOICE_LIVE_ENABLED must be true or false")
        voice_live_model = os.getenv("WORKBENCH_VOICE_LIVE_MODEL", "").strip()
        voice_live_api_version = os.getenv("WORKBENCH_VOICE_LIVE_API_VERSION", DEFAULT_API_VERSION).strip()
        knowledge_search_endpoint = os.getenv("KNOWLEDGE_SEARCH_ENDPOINT", "").strip()
        knowledge_search_index = os.getenv("KNOWLEDGE_SEARCH_INDEX", "policy-guidance").strip() or "policy-guidance"
        knowledge_search_restricted_index = os.getenv("KNOWLEDGE_SEARCH_RESTRICTED_INDEX", "").strip()
        web_search_raw = os.getenv("DOCUMENT_ASSISTANT_WEB_SEARCH_ENABLED", "false").strip().lower()
        if web_search_raw not in {"true", "false"}:
            raise ValueError("DOCUMENT_ASSISTANT_WEB_SEARCH_ENABLED must be true or false")
        web_search_domains = tuple(
            domain.strip().lower()
            for domain in os.getenv("DOCUMENT_ASSISTANT_WEB_SEARCH_ALLOWED_DOMAINS", "").split(",")
            if domain.strip()
        )
        mcp_token_sha256 = os.getenv("WORKBENCH_MCP_TOKEN_SHA256", "").strip().lower()
        ai_gateway_openai_base_url = os.getenv("AI_GATEWAY_OPENAI_BASE_URL", "").strip()
        ai_gateway_token_scope = os.getenv("AI_GATEWAY_TOKEN_SCOPE", "").strip()
        observability_url = parse_observability_url(os.getenv("WORKBENCH_OBSERVABILITY_URL", ""))
        daily_turns_per_caller = parse_daily_limit(
            os.getenv("WORKBENCH_DAILY_TURNS_PER_CALLER"), "WORKBENCH_DAILY_TURNS_PER_CALLER",
            DEFAULT_TURNS_PER_CALLER_PER_DAY)
        daily_turns_per_lab = parse_daily_limit(
            os.getenv("WORKBENCH_DAILY_TURNS_PER_LAB"), "WORKBENCH_DAILY_TURNS_PER_LAB",
            DEFAULT_TURNS_PER_LAB_PER_DAY)
        paused = os.getenv("WORKBENCH_PAUSED", "false")
        if paused not in {"true", "false"}:
            raise ValueError("WORKBENCH_PAUSED must be true or false")
        lab_evaluations = os.getenv("WORKBENCH_LAB_EVALUATIONS_ENABLED", "false")
        if lab_evaluations not in {"true", "false"}:
            raise ValueError("WORKBENCH_LAB_EVALUATIONS_ENABLED must be true or false")
        return cls(mode, endpoint, hosts, origins, Path(os.getenv("WORKBENCH_AGENTS_FILE", ROOT / "agents.json")),
               visible_agents=visible_agents, default_agent=os.getenv("WORKBENCH_DEFAULT_AGENT") or None,
               title=os.getenv("WORKBENCH_TITLE", "Foundry Agent Lab"), creation=CreationSettings.from_env(),
               entra_auth=EntraAuthSettings.from_env(),
               session_reuse_seconds=float(os.getenv("WORKBENCH_SESSION_REUSE_SECONDS", str(DEFAULT_SESSION_REUSE_SECONDS))),
               session_warm=session_warm == "true",
               library_preview=library_preview == "true", unfinished_agents=unfinished_agents == "true",
               budget_alerts=budget_alerts == "true",
               foundry_project_id=os.getenv("WORKBENCH_FOUNDRY_PROJECT_ID", ""), model_limits=model_limits,
               prebuilt_agent_models=prebuilt_agent_models,
               extra_benchmark_models=extra_benchmark_models,
               triage_model=triage_model,
               triage_router_models=triage_router_models,
               triage_timeout=triage_timeout,
               voice_live_enabled=voice_live_raw == "true",
               voice_studio_enabled=voice_live_raw != "false",
               voice_live_model=voice_live_model,
               voice_live_api_version=voice_live_api_version,
               knowledge_search_endpoint=knowledge_search_endpoint,
               knowledge_search_index=knowledge_search_index,
               knowledge_search_restricted_index=knowledge_search_restricted_index,
               document_assistant_web_search_enabled=web_search_raw == "true",
               document_assistant_web_search_allowed_domains=web_search_domains,
               mcp_token_sha256=mcp_token_sha256,
               ai_gateway_openai_base_url=ai_gateway_openai_base_url,
               ai_gateway_token_scope=ai_gateway_token_scope,
               observability_url=observability_url,
               daily_turns_per_caller=daily_turns_per_caller,
               daily_turns_per_lab=daily_turns_per_lab,
               paused=paused == "true",
               lab_evaluations_enabled=lab_evaluations == "true",
               lab_evaluation_cap_usd=parse_run_cap(os.getenv("WORKBENCH_LAB_EVALUATION_CAP_USD")),
               lab_evaluation_runs_dir=os.getenv("WORKBENCH_LAB_EVALUATION_RUNS_DIR", "").strip())

    def validate(self):
        if not isinstance(self.title, str) or not self.title.strip() or len(self.title) > 80 or any(ord(char) < 32 for char in self.title):
            raise ValueError("Workspace title must contain one to 80 printable characters")
        if not isinstance(self.timeout, (int, float)) or isinstance(self.timeout, bool) or not 1 <= self.timeout <= 180:
            raise ValueError("Review timeout must be between one and 180 seconds")
        reuse = self.session_reuse_seconds
        if not isinstance(reuse, (int, float)) or isinstance(reuse, bool) or not 0 <= reuse <= 3600:
            raise ValueError("Session reuse must be between zero and 3600 seconds")
        if self.mode not in {"preview", "private"}:
            raise ValueError("WORKBENCH_MODE must be preview or private")
        self.entra_auth.validate(
            self.mode,
            key_sha256=self.creation.key_sha256,
            private_presenter_mode=self.creation.private_presenter_mode,
        )
        self.creation.validate(self.mode, entra_enabled=self.entra_auth.enabled)
        if type(self.session_warm) is not bool:
            raise ValueError("Session warm-up enablement must be a boolean")
        if type(self.library_preview) is not bool:
            raise ValueError("Library preview enablement must be a boolean")
        if type(self.unfinished_agents) is not bool:
            raise ValueError("Unfinished agent enablement must be a boolean")
        if type(self.budget_alerts) is not bool:
            raise ValueError("Budget alert status must be a boolean")
        validate_daily_limit(self.daily_turns_per_caller, "WORKBENCH_DAILY_TURNS_PER_CALLER")
        validate_daily_limit(self.daily_turns_per_lab, "WORKBENCH_DAILY_TURNS_PER_LAB")
        if type(self.paused) is not bool:
            raise ValueError("Pause status must be a boolean")
        if type(self.lab_evaluations_enabled) is not bool:
            raise ValueError("Lab evaluation enablement must be a boolean")
        validate_run_cap(self.lab_evaluation_cap_usd)
        if not isinstance(self.lab_evaluation_runs_dir, str):
            raise ValueError("WORKBENCH_LAB_EVALUATION_RUNS_DIR must be a path")
        validate_model_limits(self.model_limits)
        if not isinstance(self.prebuilt_agent_models, dict) or any(
                not isinstance(agent_id, str) or not NAME.fullmatch(agent_id)
                or not isinstance(model, str) or not DEPLOYMENT_NAME.fullmatch(model)
                for agent_id, model in self.prebuilt_agent_models.items()):
            raise ValueError("WORKBENCH_PREBUILT_AGENT_MODELS must map agent IDs to model deployment names")
        if (not isinstance(self.extra_benchmark_models, tuple) or any(
                not isinstance(model, str) or not DEPLOYMENT_NAME.fullmatch(model)
                for model in self.extra_benchmark_models)):
            raise ValueError("WORKBENCH_BENCHMARK_MODELS must contain comma-separated model deployment names")
        if not isinstance(self.triage_model, str) or (
                self.triage_model and not DEPLOYMENT_NAME.fullmatch(self.triage_model)):
            raise ValueError("WORKBENCH_TRIAGE_MODEL must be a valid model deployment name")
        if not isinstance(self.triage_router_models, tuple):
            raise ValueError("WORKBENCH_TRIAGE_ROUTER_MODELS must be a comma-separated list of model names")
        parse_triage_router_models(",".join(self.triage_router_models))
        if (not isinstance(self.triage_timeout, (int, float))
                or isinstance(self.triage_timeout, bool)
                or not math.isfinite(self.triage_timeout)
                or not MIN_TRIAGE_TIMEOUT_SECONDS <= self.triage_timeout <= MAX_TRIAGE_TIMEOUT_SECONDS):
            raise ValueError("WORKBENCH_TRIAGE_TIMEOUT_SECONDS must be between 1 and 60 seconds")
        if type(self.voice_live_enabled) is not bool:
            raise ValueError("Voice Live enablement must be a boolean")
        if type(self.voice_studio_enabled) is not bool:
            raise ValueError("Voice studio enablement must be a boolean")
        if not isinstance(self.voice_live_model, str) or (
                self.voice_live_model and not DEPLOYMENT_NAME.fullmatch(self.voice_live_model)):
            raise ValueError("WORKBENCH_VOICE_LIVE_MODEL must be a valid model deployment name")
        if not isinstance(self.voice_live_api_version, str) or not re.fullmatch(
                r"[0-9]{4}-[0-9]{2}-[0-9]{2}(?:-[A-Za-z0-9-]+)?", self.voice_live_api_version):
            raise ValueError("WORKBENCH_VOICE_LIVE_API_VERSION must be a valid API version")
        if not isinstance(self.knowledge_search_endpoint, str):
            raise ValueError("KNOWLEDGE_SEARCH_ENDPOINT must be a string")
        if self.knowledge_search_endpoint:
            parsed_search = urlparse(self.knowledge_search_endpoint)
            if (parsed_search.scheme != "https"
                    or not (parsed_search.hostname or "").endswith(".search.windows.net")
                    or parsed_search.port not in (None, 443)
                    or parsed_search.username or parsed_search.password
                    or parsed_search.query or parsed_search.fragment):
                raise ValueError("KNOWLEDGE_SEARCH_ENDPOINT must be an https://*.search.windows.net URL")
        if not isinstance(self.knowledge_search_index, str) or not re.fullmatch(
                r"[a-z0-9][a-z0-9-]{0,127}", self.knowledge_search_index):
            raise ValueError("KNOWLEDGE_SEARCH_INDEX must be a valid Azure AI Search index name")
        if not isinstance(self.knowledge_search_restricted_index, str) or (
                self.knowledge_search_restricted_index
                and not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,126}[a-z0-9])?", self.knowledge_search_restricted_index)):
            raise ValueError("KNOWLEDGE_SEARCH_RESTRICTED_INDEX must be a valid Azure AI Search index name")
        if not isinstance(self.mcp_token_sha256, str) or (
                self.mcp_token_sha256 and not re.fullmatch(r"[0-9a-f]{64}", self.mcp_token_sha256)):
            raise ValueError("WORKBENCH_MCP_TOKEN_SHA256 must be a 64-character lowercase SHA-256 hex digest")
        if not isinstance(self.ai_gateway_openai_base_url, str):
            raise ValueError("AI_GATEWAY_OPENAI_BASE_URL must be a string")
        if self.ai_gateway_openai_base_url:
            validate_ai_gateway_openai_base_url(self.ai_gateway_openai_base_url)
        if not isinstance(self.ai_gateway_token_scope, str):
            raise ValueError("AI_GATEWAY_TOKEN_SCOPE must be a string")
        if self.ai_gateway_token_scope:
            if not self.ai_gateway_openai_base_url:
                raise ValueError("AI_GATEWAY_TOKEN_SCOPE requires AI_GATEWAY_OPENAI_BASE_URL")
            validate_token_scope(self.ai_gateway_token_scope, setting_name="AI_GATEWAY_TOKEN_SCOPE")
        if self.observability_url is not None and not is_valid_observability_url(self.observability_url):
            raise ValueError("WORKBENCH_OBSERVABILITY_URL must be an https:// URL with a host")
        if not isinstance(self.foundry_project_id, str):
            raise ValueError("Foundry project ID must be a string")
        if self.foundry_project_id:
            match = FOUNDRY_PROJECT_ID.fullmatch(self.foundry_project_id)
            try:
                valid = bool(match) and str(UUID(match.group(1))) == match.group(1).lower()
            except ValueError:
                valid = False
            if not valid:
                raise ValueError("WORKBENCH_FOUNDRY_PROJECT_ID must be a Foundry project resource ID")
            parsed = urlparse(self.endpoint)
            if (self.mode == "private" and
                    ((parsed.hostname or "").lower() != f"{match.group(3).lower()}.services.ai.azure.com"
                     or parsed.path != f"/api/projects/{match.group(4)}")):
                raise ValueError("WORKBENCH_FOUNDRY_PROJECT_ID must name the project in FOUNDRY_PROJECT_ENDPOINT")
        if self.library_preview_enabled and not DEPLOYMENT_NAME.fullmatch(self.creation.model):
            raise ValueError("Library previews need an existing model deployment name")
        if not self.hosts or any("*" in host or "/" in host for host in self.hosts):
            raise ValueError("Explicit allowed hosts are required")
        if not self.origins:
            raise ValueError("Explicit browser origins are required")
        for origin in self.origins:
            parsed = urlparse(origin)
            if parsed.scheme not in {"http", "https"} or not parsed.netloc or parsed.path or parsed.query or parsed.fragment or parsed.username:
                raise ValueError("Invalid browser origin")
            if self.mode == "private" and parsed.scheme != "https":
                raise ValueError("Private mode requires HTTPS origins")
        if self.mode == "private":
            parsed = urlparse(self.endpoint)
            if (parsed.scheme != "https" or not (parsed.hostname or "").endswith(".services.ai.azure.com")
                    or parsed.port not in (None, 443) or parsed.username or parsed.password
                    or parsed.params or parsed.query or parsed.fragment
                    or not re.fullmatch(r"/api/projects/[A-Za-z0-9_-]+", parsed.path)):
                raise ValueError("Private mode requires a Foundry project endpoint")
        elif any(host not in {"localhost", "127.0.0.1"} for host in self.hosts):
            raise ValueError("Preview mode is restricted to localhost")

    @property
    def foundry_portal(self):
        """Foundry portal URL for the project, in the form the Azure Developer CLI prints."""
        match = FOUNDRY_PROJECT_ID.fullmatch(self.foundry_project_id or "")
        if self.mode != "private" or not match:
            return None
        subscription, group, account, project = match.groups()
        encoded = base64.urlsafe_b64encode(UUID(subscription).bytes).decode().rstrip("=")
        return f"https://ai.azure.com/nextgen/r/{encoded},{group},,{account},{project}"

    @property
    def library_preview_enabled(self):
        return self.mode == "private" and self.library_preview is True and bool(self.creation.model)

    @property
    def benchmark_models(self):
        """Ordered, deduplicated allowlist of operator-configured deployment names for preview benchmarking."""
        if not self.library_preview_enabled:
            return ()
        ordered, seen = [], set()
        candidates = (
            self.creation.model,
            *self.creation.models.values(),
            *sorted(self.model_limits),
            *self.extra_benchmark_models,
        )
        for name in candidates:
            if isinstance(name, str) and DEPLOYMENT_NAME.fullmatch(name) and name not in seen:
                seen.add(name)
                ordered.append(name)
        return tuple(ordered)

    def library_preview_capability(self):
        reason = ("local_preview" if self.mode == "preview" else "not_enabled" if self.library_preview is not True else
                  "model_not_configured" if not self.creation.model else None)
        enabled = reason is None
        return {
            "enabled": enabled,
            "reason": reason,
            "agent": PREVIEW_AGENT,
            "default_model": self.creation.model if enabled else None,
            "benchmark_models": list(self.benchmark_models) if enabled else [],
        }


def validate_agent(agent):
    required = {"id", "label", "category", "description", "agent", "tools"}
    if not isinstance(agent, dict) or not required <= set(agent) or set(agent) - required - {"prompts", "guidance", "model", "agent_kind"}:
        raise ValueError("Invalid agent configuration")
    if "agent_kind" in agent and agent["agent_kind"] not in {"hosted", "prompt"}:
        raise ValueError("Invalid agent kind")
    if "model" in agent and (not isinstance(agent["model"], str) or not DEPLOYMENT_NAME.fullmatch(agent["model"])):
        raise ValueError("Invalid agent model deployment")
    for key in ("id", "agent"):
        if not isinstance(agent[key], str) or not NAME.fullmatch(agent[key]):
            raise ValueError("Invalid agent name")
    if CREATED_ID.fullmatch(agent["id"]) or PREVIEW_ID.fullmatch(agent["id"]) or agent["id"] == AUTO_AGENT_ID:
        raise ValueError("The created-agent, library-preview, and auto-route identifier namespace is reserved")
    for key in ("label", "category", "description"):
        if not isinstance(agent[key], str) or not agent[key].strip():
            raise ValueError("Agent display fields must be nonempty")
    if "guidance" in agent:
        guidance = agent["guidance"]
        if (not isinstance(guidance, dict)
                or set(guidance) != {"input", "output", "limits", "delegation", "configuration"}
                or any(not isinstance(value, str) or not 1 <= len(value.strip()) <= 1200
                       for value in guidance.values())):
            raise ValueError("Invalid agent guidance")
    if not isinstance(agent["tools"], dict) or any(
        not isinstance(tool, str) or not NAME.fullmatch(tool) or not isinstance(target, str) or not NAME.fullmatch(target)
        for tool, target in agent["tools"].items()
    ):
        raise ValueError("Invalid specialist bindings")
    prompts = agent.setdefault("prompts", [])
    if not isinstance(prompts, list) or len(prompts) > 6:
        raise ValueError("Configure up to six starter prompts per agent")
    for prompt in prompts:
        if (not isinstance(prompt, dict) or set(prompt) != {"label", "text"}
                or not isinstance(prompt["label"], str) or not 1 <= len(prompt["label"].strip()) <= 80
                or not isinstance(prompt["text"], str) or not 1 <= len(prompt["text"].strip()) <= 4000):
            raise ValueError("Invalid starter prompt")


def load_agents(path, model_overrides=None):
    agents = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(agents, list) or not 1 <= len(agents) <= 16:
        raise ValueError("Configure between one and sixteen agents")
    identifiers = set()
    for agent in agents:
        validate_agent(agent)
        if agent["id"] in identifiers:
            raise ValueError("Duplicate agent identifier")
        identifiers.add(agent["id"])
        if model_overrides is not None and agent["id"] in model_overrides:
            agent["model"] = model_overrides[agent["id"]]
    if model_overrides is not None and set(model_overrides) - identifiers:
        raise ValueError("WORKBENCH_PREBUILT_AGENT_MODELS must name configured agents")
    return agents


def chat_prompt(data, registry):
    """Return the Responses input for a valid chat request body, or None when it is invalid."""
    if (not isinstance(data, dict)
            or not {"agent_id", "input"} <= set(data) <= {"agent_id", "input", "history", "thread", "model"} or
            not isinstance(data["agent_id"], str) or
            (data["agent_id"] not in registry
             and data["agent_id"] != AUTO_AGENT_ID
             and not CREATED_ID.fullmatch(data["agent_id"])
             and not PREVIEW_ID.fullmatch(data["agent_id"])) or
            not isinstance(data["input"], str) or not data["input"].strip() or len(data["input"]) > MAX_CHARACTERS):
        return None
    if "thread" in data and (not isinstance(data["thread"], str) or not THREAD.fullmatch(data["thread"])):
        return None
    if "model" in data and data["model"] is not None and (
            not isinstance(data["model"], str) or not DEPLOYMENT_NAME.fullmatch(data["model"])):
        return None
    history = data.get("history", [])
    if not isinstance(history, list) or len(history) > MAX_HISTORY_TURNS * 2 or len(history) % 2:
        return None
    for index, message in enumerate(history):
        if (not isinstance(message, dict) or set(message) != {"role", "content"} or
                message["role"] != ("user" if index % 2 == 0 else "assistant") or
                not isinstance(message["content"], str) or not message["content"].strip()):
            return None
    if sum(len(message["content"]) for message in history) + len(data["input"]) > MAX_CHARACTERS:
        return None
    return history + [{"role": "user", "content": data["input"]}] if history else data["input"]


@contextmanager
def timed_step(timings, stage):
    """Record the step in progress and, even if it fails or is cancelled, how long it ran."""
    timings["stage"] = stage
    started = time.monotonic()
    try:
        yield
    finally:
        timings[f"{stage}_ms"] = round((time.monotonic() - started) * 1000)


def _response_text(response, output):
    """Return response.output_text, or assemble text parts from message output items when blank."""
    text = getattr(response, "output_text", None) if response is not None else None
    if isinstance(text, str) and text.strip():
        return text
    if isinstance(output, list):
        parts = []
        for item in output:
            if not isinstance(item, dict) or item.get("type") != "message":
                continue
            for content in item.get("content") or ():
                if (
                    isinstance(content, dict)
                    and content.get("type") in {"output_text", "text"}
                    and isinstance(content.get("text"), str)
                    and content["text"]
                ):
                    parts.append(content["text"])
        if parts:
            return "".join(parts)
    return text if isinstance(text, str) else ""


def _flatten_hosted_history(prompt):
    """Collapse a multi-turn role list into a single string matching single-turn hosted input."""
    if not isinstance(prompt, list) or not prompt:
        return prompt
    if len(prompt) == 1:
        return str(prompt[0].get("content") or "")
    lines = ["Conversation history (previous turns, oldest first):"]
    for item in prompt[:-1]:
        role = "Assistant" if item.get("role") == "assistant" else "User"
        lines.append(f"\n{role}:\n{item.get('content') or ''}")
    lines.append(f"\nCurrent user message:\n{prompt[-1].get('content') or ''}")
    return "\n".join(lines)


def _is_rate_limited_response(response, stream_error_code=None, stream_rate_limited=False):
    if stream_rate_limited:
        return True
    error = getattr(response, "error", None) if response is not None else None
    error_code = error.get("code") if isinstance(error, dict) else getattr(error, "code", None)
    error_message = error.get("message") if isinstance(error, dict) else getattr(error, "message", None)
    combined = f"{stream_error_code or ''} {error_code or ''} {error_message or ''}".lower()
    return any(
        marker in combined
        for marker in ("rate_limit", "rate limit", "too many requests", "429", "tokens per minute")
    )


def _hosted_incomplete_log(
    agent,
    response,
    output,
    *,
    had_history,
    reuse,
    stream_error_code=None,
    rate_limited=False,
    retrying_flattened=False,
):
    """Build a strictly non-PII structured event payload for incomplete hosted responses."""
    status = getattr(response, "status", None) if response is not None else "no_terminal_event"
    incomplete_details = getattr(response, "incomplete_details", None) if response is not None else None
    incomplete_reason = (
        incomplete_details.get("reason")
        if isinstance(incomplete_details, dict)
        else getattr(incomplete_details, "reason", None)
    )
    error = getattr(response, "error", None) if response is not None else None
    error_code = (
        error.get("code") if isinstance(error, dict) else getattr(error, "code", None)
    ) or stream_error_code
    output_types = [
        item["type"]
        for item in (output or ())
        if isinstance(item, dict) and isinstance(item.get("type"), str)
    ][:32]
    return {
        "event": "workbench_hosted_incomplete",
        "agent": agent.get("agent") if isinstance(agent, dict) else None,
        "status": status,
        "incomplete_reason": incomplete_reason,
        "error_code": error_code,
        "rate_limited": bool(rate_limited),
        "output_types": output_types,
        "had_history": bool(had_history),
        "reuse": reuse,
        "retrying_flattened": bool(retrying_flattened),
    }


def _worth_a_new_session(problem, *, had_history, rate_limited):
    """True when a call on a reused session failed in a way a new session may fix."""
    if isinstance(problem, (ModelBudgetWait, StreamTooLargeError, TimeoutError)) or is_content_filter_error(problem):
        return False
    if isinstance(problem, RuntimeError):
        # With history, review() already retries this one without a session, using flattened history.
        return str(problem) == "response_stream_error" and not had_history and not rate_limited
    status = getattr(problem, "status_code", None)
    if isinstance(status, int):
        return status not in SESSION_RETRY_EXCLUDED_STATUSES
    # The SDK raises an error sent inside a stream with a body but no HTTP status.
    body = getattr(problem, "body", None)
    if not isinstance(body, dict):
        return False
    code = str(body.get("code") or "").lower()
    return "rate_limit" not in code and code not in {"429", "too_many_requests"}


def _telemetry_error_code(problem):
    """Map an invocation exception to an allowlisted metadata-only telemetry error code."""
    if isinstance(problem, ModelBudgetWait):
        return "busy"
    if isinstance(problem, StreamTooLargeError):
        return "response_too_large"
    if isinstance(problem, TimeoutError):
        return "timeout"
    if isinstance(problem, ContentFilterBlocked) or is_content_filter_error(problem):
        return "content_filtered"
    if getattr(problem, "status_code", None) == 429:
        return "busy"
    return "backend_unavailable"


def _field(value, name):
    getter = getattr(value, "get", None)
    return getter(name) if callable(getter) else getattr(value, name, None)


def routed_agent_version(record):
    """Return the agent version that new sessions run on, or None when the endpoint splits traffic."""
    rules = _field(_field(_field(record, "agent_endpoint"), "version_selector"), "version_selection_rules")
    if rules:
        version = _field(rules[0], "agent_version") if len(rules) == 1 else None
    else:
        version = _field(_field(_field(record, "versions"), "latest"), "version")
    return str(version) if version else None


class FoundryGateway:
    def __init__(
        self,
        settings,
        *,
        mcp_plane: MCPToolPlane | None = None,
        telemetry: LabTelemetry | None = None,
        ai_gateway_openai_base_url: str | None = None,
        ai_gateway_token_scope: str | None = None,
    ):
        self.settings = settings
        self.mcp_plane = mcp_plane
        self._telemetry = telemetry if telemetry is not None else LabTelemetry.disabled()
        raw_gateway_url = (
            getattr(settings, "ai_gateway_openai_base_url", "")
            if ai_gateway_openai_base_url is None else ai_gateway_openai_base_url
        )
        raw_gateway_scope = (
            getattr(settings, "ai_gateway_token_scope", "")
            if ai_gateway_token_scope is None else ai_gateway_token_scope
        )
        self._ai_gateway_openai_base_url = (
            validate_ai_gateway_openai_base_url(raw_gateway_url) if raw_gateway_url else ""
        )
        self._ai_gateway_token_scope = (
            validate_token_scope(raw_gateway_scope, setting_name="AI_GATEWAY_TOKEN_SCOPE")
            if raw_gateway_scope else ""
        )
        if self._ai_gateway_token_scope and not self._ai_gateway_openai_base_url:
            raise ValueError("AI_GATEWAY_TOKEN_SCOPE requires AI_GATEWAY_OPENAI_BASE_URL")
        self._credential = self._project = self._http_client = None
        self._sessions = {}
        self._triage_pin_resume_at = 0.0
        self._warming = {}
        self._discarding = set()

    async def check(self, agents, timings=None):
        """Sign in, then read each agent. `timings` gets the step in progress, durations (ms), and per-agent results."""
        from azure.ai.projects.aio import AIProjectClient
        from azure.identity.aio import ManagedIdentityCredential

        timings = {} if timings is None else timings
        async with ManagedIdentityCredential(client_id=os.getenv("AZURE_CLIENT_ID")) as credential, AIProjectClient(
            endpoint=self.settings.endpoint, credential=credential, allow_preview=True,
            connection_timeout=5, read_timeout=5, retry_total=0,
        ) as project:
            # The client asks for the same scope, so the reads below reuse this token and are timed on its own.
            with timed_step(timings, "token"):
                await credential.get_token(FOUNDRY_SCOPE)
            agent_results = []
            first_error = None
            with timed_step(timings, "read"):
                for agent in agents:
                    agent_started = time.monotonic()
                    entry = {
                        "id": agent.get("id") or agent["agent"],
                        "agent": agent["agent"],
                        "kind": agent.get("agent_kind", "hosted"),
                    }
                    try:
                        await project.agents.get(agent["agent"])
                    except Exception as problem:
                        entry["status"] = "unavailable"
                        entry["elapsed_ms"] = round((time.monotonic() - agent_started) * 1000)
                        entry["error_type"] = type(problem).__name__
                        if first_error is None:
                            first_error = problem
                    else:
                        entry["status"] = "ready"
                        entry["elapsed_ms"] = round((time.monotonic() - agent_started) * 1000)
                    agent_results.append(entry)
                timings["agents"] = agent_results
            if first_error is not None:
                raise first_error

    def _ensure_transport(self):
        if self._credential is None:
            from azure.identity.aio import ManagedIdentityCredential

            self._credential = ManagedIdentityCredential(client_id=os.getenv("AZURE_CLIENT_ID"))
        if self._http_client is None:
            from openai import DefaultAsyncHttpxClient

            self._http_client = DefaultAsyncHttpxClient()

    def _review_project(self):
        if self._project is None:
            from azure.ai.projects.aio import AIProjectClient

            self._ensure_transport()
            self._project = AIProjectClient(endpoint=self.settings.endpoint, credential=self._credential, allow_preview=True)
        return self._project

    def _direct_model_client(self, *, timeout):
        """Return the Responses client for direct model calls (library preview and auto-route triage).

        When ``AI_GATEWAY_OPENAI_BASE_URL`` is configured, direct model calls route through
        the APIM AI Gateway with Entra bearer authentication while ``review()`` continues
        calling Foundry Agent Service directly for managed sessions and agent orchestration.
        """
        if not self._ai_gateway_openai_base_url:
            return self._review_project().get_openai_client(
                timeout=timeout, max_retries=0, http_client=self._http_client,
            )
        from openai import AsyncOpenAI

        self._ensure_transport()
        return AsyncOpenAI(
            base_url=self._ai_gateway_openai_base_url,
            api_key=build_async_bearer_token_provider(
                self._credential,
                self._ai_gateway_token_scope or AI_GATEWAY_DEFAULT_SCOPE,
            ),
            timeout=timeout,
            max_retries=0,
            http_client=self._http_client,
        )

    async def review(self, agent, prompt, thread=None, usage=None, on_event=None, *, routing_mode=None):
        with self._telemetry.trace_agent_invocation(
            agent_name=agent["agent"],
            agent_kind=agent.get("agent_kind") or "hosted",
            routing_mode=routing_mode,
        ) as trace_recorder:
            # The leased session, unless a completed turn puts it back in the cache. Any other end leaves it unused
            # (failure, cancel, incomplete, replaced), so it is deleted rather than left allocated until it idles out.
            abandoned = None
            try:
                # Reuses the cached token and open connections. The per-agent client shares the pool, so closing it would close the pool.
                client = self._review_project().get_openai_client(
                    agent_name=agent["agent"], timeout=self.settings.timeout, max_retries=0, http_client=self._http_client,
                )
                # A chat thread reuses its Foundry session to skip a hosted sandbox cold start. Prompt agents have no sandbox container.
                key = self._session_key(agent, thread)
                leased = await self._lease_session(key)
                reuse = "hit" if leased else "miss" if key else "disabled"
                if leased and time.monotonic() - leased[1] >= self.settings.session_reuse_seconds:
                    self._discard_session(key, leased)
                    leased = None
                    reuse = "expired"
                abandoned = (key, leased) if leased else None
                LOGGER.info(json.dumps({"event": "workbench_session", "reuse": reuse, "cached_sessions": len(self._sessions)}))
                had_history = isinstance(prompt, list)
                options = {"extra_body": {"agent_session_id": leased[0]}} if leased else {}
                emitted = False
                retried = False

                async def _forward(payload):
                    nonlocal emitted
                    emitted = True
                    await on_event(payload)

                async def _invoke(input_payload, call_options, diagnostics=None):
                    diagnostics = {} if diagnostics is None else diagnostics
                    saw_text = False
                    if on_event is not None:
                        stream = await client.responses.create(input=input_payload, store=False, stream=True, **call_options)
                        response, saw_text = await consume_response_stream(
                            stream, on_event=_forward, diagnostics=diagnostics,
                        )
                    else:
                        response = await client.responses.create(input=input_payload, store=False, stream=False, **call_options)
                    output = response.model_dump().get("output", []) if response is not None else []
                    if agent.get("agent_kind") == "prompt":
                        # Hosted agents log their own routing choice inside the runtime.
                        log_lab_routing(response)
                    text = _response_text(response, output)
                    return response, output, text, saw_text, diagnostics.get("error_code")

                async def _invoke_first(diagnostics):
                    nonlocal leased, reuse, retried
                    try:
                        return await _invoke(prompt, options, diagnostics)
                    except Exception as problem:
                        # A new session alone doesn't change the rejected history payload.
                        rejected_history = (
                            had_history and agent.get("agent_kind") != "prompt"
                            and getattr(problem, "status_code", None) == 400
                            and getattr(problem, "code", None) == "invalid_value"
                        )
                        # Once anything reached the page, a second call would repeat text or tool activity.
                        if emitted or (not leased and not rejected_history) or not _worth_a_new_session(
                            problem, had_history=had_history, rate_limited=bool(diagnostics.get("rate_limited")),
                        ):
                            raise
                        LOGGER.warning(json.dumps({
                            "event": "workbench_session_retry", "agent": agent.get("agent"), **failure_fields(problem),
                            **({"retry_input": "flattened_history"} if rejected_history else {}),
                        }))
                    leased = None
                    retried = True
                    reuse = "retry_flattened" if rejected_history else "retry_new_session"
                    diagnostics.clear()
                    retry_prompt = _flatten_hosted_history(prompt) if rejected_history else prompt
                    return await _invoke(retry_prompt, {}, diagnostics)

                first_diagnostics = {}
                try:
                    response, output, text, saw_text, stream_error_code = await _invoke_first(first_diagnostics)
                except RuntimeError as problem:
                    if str(problem) != "response_stream_error" or not had_history or first_diagnostics.get("saw_text"):
                        raise
                    response, output, text, saw_text = None, [], "", False
                    stream_error_code = first_diagnostics.get("error_code") or "response_stream_error"

                if response is not None and response_content_filtered(response):
                    raise ContentFilterBlocked("content_filter")
                if response is not None:
                    usage_entry = usage_record(response, agent_name=agent.get("agent"))
                    if usage is not None:
                        usage.append(usage_entry)
                    trace_recorder.record_usage([usage_entry])

                incomplete = response is None or response.status != "completed" or not text.strip()
                rate_limited = _is_rate_limited_response(
                    response, stream_error_code, bool(first_diagnostics.get("rate_limited")),
                )
                if incomplete and rate_limited:
                    LOGGER.warning(json.dumps(_hosted_incomplete_log(
                        agent, response, output,
                        had_history=had_history, reuse=reuse,
                        stream_error_code=stream_error_code, rate_limited=True, retrying_flattened=False,
                    )))
                    raise ModelBudgetWait(15)

                if incomplete and had_history and not saw_text and not retried:
                    LOGGER.warning(json.dumps(_hosted_incomplete_log(
                        agent, response, output,
                        had_history=had_history, reuse=reuse,
                        stream_error_code=stream_error_code, rate_limited=False, retrying_flattened=True,
                    )))
                    if on_event is not None:
                        await on_event({"type": "reset"})
                    leased = None
                    reuse = "retry_flattened"
                    retry_diagnostics = {}
                    response, output, text, _, stream_error_code = await _invoke(
                        _flatten_hosted_history(prompt), {}, retry_diagnostics,
                    )
                    if response is not None and response_content_filtered(response):
                        raise ContentFilterBlocked("content_filter")
                    if response is not None:
                        usage_entry = usage_record(response, agent_name=agent.get("agent"))
                        if usage is not None:
                            usage.append(usage_entry)
                        trace_recorder.record_usage([usage_entry])
                    incomplete = response is None or response.status != "completed" or not text.strip()
                    rate_limited = _is_rate_limited_response(
                        response, stream_error_code, bool(retry_diagnostics.get("rate_limited")),
                    )
                    if incomplete and rate_limited:
                        LOGGER.warning(json.dumps(_hosted_incomplete_log(
                            agent, response, output,
                            had_history=had_history, reuse=reuse,
                            stream_error_code=stream_error_code, rate_limited=True, retrying_flattened=False,
                        )))
                        raise ModelBudgetWait(15)

                if incomplete:
                    trace_recorder.mark_error("incomplete_response")
                    LOGGER.warning(json.dumps(_hosted_incomplete_log(
                        agent, response, output,
                        had_history=had_history, reuse=reuse,
                        stream_error_code=stream_error_code, rate_limited=rate_limited, retrying_flattened=False,
                    )))
                    if response is None:
                        return "incomplete", "", []

                if key and not incomplete:
                    session_id = (getattr(response, "model_extra", None) or {}).get("agent_session_id") or (leased and leased[0])
                    # The window slides: the session was just used, so it counts from now (it is idle only from here).
                    self._keep_session(key, session_id, time.monotonic())
                    if leased and session_id == leased[0]:
                        abandoned = None
                if isinstance(text, str):
                    cleaned = collapse_duplicate_hosted_reply(text, output)
                    if cleaned != text:
                        LOGGER.info(json.dumps({
                            "event": "workbench_hosted_reply_duplicate_collapsed",
                            "agent": agent.get("agent"),
                        }))
                        text = cleaned
                return response.status, text, output
            except Exception as problem:
                trace_recorder.mark_error(_telemetry_error_code(problem))
                raise
            finally:
                if abandoned is not None:
                    self._discard_session(*abandoned)

    async def preview(self, agent, prompt, thread=None, usage=None, admit_model_call=None, instructions=None,
                      model=None, on_event=None, *, routing_mode=None):
        # A library preview calls the model deployment directly; there is no hosted agent or session to reuse.
        call_usage = usage if usage is not None else []
        usage_start = len(call_usage)
        with self._telemetry.trace_agent_invocation(
            agent_name=agent.get("agent") or agent["template_id"],
            agent_kind="preview",
            routing_mode=routing_mode,
        ) as trace_recorder:
            try:
                deployment = model or self.settings.creation.model_for(agent["model_profile"])
                client = self._direct_model_client(timeout=self.settings.timeout)
                preview_options = {
                    "template_id": agent["template_id"], "model": deployment, "prompt": prompt,
                    "reasoning": self.settings.creation.preview_includes_encrypted_reasoning(
                        agent["model_profile"], deployment=deployment,
                    ),
                    "usage": call_usage, "admit_model_call": admit_model_call, "instructions": instructions,
                    "mcp_plane": self.mcp_plane,
                }
                if on_event is not None:
                    preview_options["on_event"] = on_event
                status, text, output = await run_preview(client, **preview_options)
                if status != "completed" or not isinstance(text, str) or not text.strip():
                    trace_recorder.mark_error("incomplete_response")
                LOGGER.info(json.dumps({"event": "workbench_library_preview", "template_id": agent["template_id"],
                                        "deployment": deployment, "status": status,
                                        "tool_calls": sum(item.get("type") == "function_call" for item in output)}))
                return status, text, output
            except Exception as problem:
                trace_recorder.mark_error(_telemetry_error_code(problem))
                raise
            finally:
                trace_recorder.record_usage(call_usage[usage_start:])

    async def classify_intent(
        self,
        model,
        instructions,
        excerpt,
        *,
        timeout_seconds=TRIAGE_TIMEOUT_SECONDS,
        max_output_tokens=TRIAGE_MAX_OUTPUT_TOKENS,
        usage=None,
    ):
        with self._telemetry.trace_agent_invocation(
            agent_name="auto-route-triage",
            agent_kind="triage",
        ) as trace_recorder:
            try:
                client = self._direct_model_client(timeout=timeout_seconds)
                request = {
                    "model": model,
                    "instructions": instructions,
                    "input": excerpt,
                    "max_output_tokens": max_output_tokens,
                    "store": False,
                    "stream": False,
                }
                pin = {}
                if time.monotonic() >= self._triage_pin_resume_at:
                    pin = triage_router_options(model, getattr(self.settings, "triage_router_models", ()))
                try:
                    response = await client.responses.create(**request, **pin)
                except Exception as problem:
                    # A 400 with the pin sent usually means none of the pinned models is deployed.
                    # Retry once with the router's own choice, and skip the pin for a while.
                    if not pin or getattr(problem, "status_code", None) != 400 or is_content_filter_error(problem):
                        raise
                    self._triage_pin_resume_at = time.monotonic() + TRIAGE_PIN_COOLDOWN_SECONDS
                    LOGGER.warning(json.dumps({
                        "event": "workbench_triage_router_pin_rejected",
                        "deployment": model,
                        "router_models": pin["extra_body"]["routing_config"]["models"],
                        "retry": "without_routing_config",
                        "cooldown_seconds": TRIAGE_PIN_COOLDOWN_SECONDS,
                    }))
                    response = await client.responses.create(**request)
                if response_content_filtered(response):
                    raise ContentFilterBlocked("content_filter")
                if response is not None:
                    usage_entry = usage_record(response)
                    if usage is not None:
                        usage.append(usage_entry)
                    trace_recorder.record_usage([usage_entry])
                    log_lab_routing(response)
                response_status = getattr(response, "status", None)
                if response is None or (response_status is not None and response_status != "completed"):
                    trace_recorder.mark_error("incomplete_response")
                return getattr(response, "output_text", "") or ""
            except Exception as problem:
                trace_recorder.mark_error(_telemetry_error_code(problem))
                raise

    def _session_key(self, agent, thread):
        if agent.get("agent_kind") == "prompt" or not thread or self.settings.session_reuse_seconds <= 0:
            return None
        return (thread, agent["agent"])

    def _fresh_session(self, key):
        cached = self._sessions.get(key)
        return bool(cached) and time.monotonic() - cached[1] < self.settings.session_reuse_seconds

    async def _lease_session(self, key):
        """Take the cached session for this key, first waiting briefly for a warm-up that is already running."""
        if not key:
            return None
        warming = self._warming.get(key)
        if warming is not None and not warming.done():
            try:
                await asyncio.wait_for(asyncio.shield(warming), WARM_JOIN_SECONDS)
            except asyncio.CancelledError:
                if not warming.cancelled():
                    raise
            except Exception as problem:
                LOGGER.info(json.dumps({"event": "workbench_session_warm_join", "error_type": type(problem).__name__}))
        return self._sessions.pop(key, None)

    def warm_session(self, agent, thread):
        """Start creating the thread's hosted session in the background. Returns skipped, ready or warming at once."""
        key = self._session_key(agent, thread)
        if key is None or not self.settings.session_warm or self.settings.mode != "private":
            return "skipped"
        if self._fresh_session(key):
            return "ready"
        task = self._warming.get(key)
        if task is not None and not task.done():
            return "warming"
        if len(self._warming) >= MAX_WARMING_SESSIONS:
            return "skipped"
        task = asyncio.create_task(self._warm(key, agent))
        self._warming[key] = task
        task.add_done_callback(lambda done: self._warming.get(key) is done and self._warming.pop(key, None))
        return "warming"

    async def _warm(self, key, agent):
        """Create the hosted session with no model call and cache it for the thread's first turn. Never raises."""
        started, outcome, error_type, session_id = time.monotonic(), "failed", None, None
        try:
            async with asyncio.timeout(WARM_TIMEOUT_SECONDS):
                project = self._review_project()
                version = routed_agent_version(await project.agents.get(agent["agent"]))
                if version is None:
                    outcome = "unrouted"
                    return
                from azure.ai.projects.models import VersionRefIndicator

                session = await project.agents.create_session(
                    agent["agent"], version_indicator=VersionRefIndicator(agent_version=version))
                session_id = _field(session, "agent_session_id")
                while _field(session, "status") not in WARM_READY_STATES and isinstance(session_id, str):
                    if _field(session, "status") != "creating":
                        outcome = "not_ready"
                        return
                    await asyncio.sleep(0.5)
                    session = await project.agents.get_session(agent["agent"], session_id)
                if not isinstance(session_id, str) or not session_id:
                    return
                if self._fresh_session(key):
                    outcome = "superseded"
                else:
                    self._keep_session(key, session_id, started)
                    outcome = "ready"
        except Exception as problem:
            error_type = type(problem).__name__
        finally:
            elapsed_ms = round((time.monotonic() - started) * 1000)
            # Only a cached session is reused later; every other created session would idle until Foundry expires it.
            if outcome != "ready" and isinstance(session_id, str) and session_id:
                await self._delete_session(agent["agent"], session_id)
            fields = {"event": "workbench_session_warm", "agent": agent.get("agent"), "outcome": outcome,
                      "elapsed_ms": elapsed_ms}
            if error_type:
                fields["error_type"] = error_type
            LOGGER.info(json.dumps(fields))

    async def _delete_session(self, agent_name, session_id):
        """Best-effort delete of a hosted session this gateway no longer tracks. Logs only the error type."""
        project = self._project
        if project is None:
            return
        try:
            async with asyncio.timeout(SESSION_DELETE_TIMEOUT_SECONDS):
                await project.agents.delete_session(agent_name, session_id)
        except Exception as problem:
            LOGGER.info(json.dumps({"event": "workbench_session_delete", "error_type": type(problem).__name__}))

    def _discard_session(self, key, entry):
        """Delete a dropped cache entry in the background. Without a running loop the session is left to expire."""
        try:
            task = asyncio.get_running_loop().create_task(self._delete_session(key[1], entry[0]))
        except RuntimeError:
            return
        self._discarding.add(task)
        task.add_done_callback(self._discarding.discard)

    def _keep_session(self, key, session_id, last_used):
        now, reuse = time.monotonic(), self.settings.session_reuse_seconds
        if not isinstance(session_id, str) or not session_id:
            return
        if now - last_used >= reuse:
            self._discard_session(key, (session_id, last_used))
            return
        replaced = self._sessions.get(key)
        if replaced is not None and replaced[0] != session_id:
            self._discard_session(key, replaced)
        self._sessions[key] = (session_id, last_used)
        expired = [item for item, (_, since) in self._sessions.items() if now - since >= reuse]
        for stale in expired:
            self._discard_session(stale, self._sessions.pop(stale))
        evicted = 0
        while len(self._sessions) > MAX_REUSED_SESSIONS:
            oldest = next(iter(self._sessions))
            self._discard_session(oldest, self._sessions.pop(oldest))
            evicted += 1
        if expired or evicted:
            LOGGER.info(json.dumps({"event": "workbench_session_eviction", "expired": len(expired),
                                   "capacity": evicted, "cached_sessions": len(self._sessions)}))

    async def close(self):
        cached, self._sessions = list(self._sessions.items()), {}
        warming, self._warming = list(self._warming.values()), {}
        for task in warming:
            task.cancel()
        await asyncio.gather(*warming, return_exceptions=True)
        for key, entry in cached:
            self._discard_session(key, entry)
        await asyncio.gather(*self._discarding, return_exceptions=True)
        http_client, project, credential = self._http_client, self._project, self._credential
        self._credential = self._project = self._http_client = None
        if http_client is not None:
            await http_client.aclose()
        if project is not None:
            await project.close()
        if credential is not None:
            await credential.close()


def retry_after_seconds(problem):
    """Seconds to wait after a model rate limit: its Retry-After hint, kept between 1 and 60, else 60."""
    headers = getattr(getattr(problem, "response", None), "headers", None) or {}
    try:
        return min(60, max(1, math.ceil(float(headers.get("retry-after")))))
    except (AttributeError, TypeError, ValueError, OverflowError):
        return 60


def collapse_duplicate_prompt_reply(text):
    """Keep one copy of a substantial list when two identical answers are glued together."""
    stripped = text.strip()
    midpoint, remainder = divmod(len(stripped), 2)
    if remainder or midpoint < 120:
        return text
    half = stripped[:midpoint]
    if half != stripped[midpoint:] or not REPLY_BULLET.match(half):
        return text
    if len({item.rstrip() for item in REPLY_BULLET.findall(half)}) < 3:
        return text
    return half


def collapse_duplicate_hosted_reply(text, output=None):
    """Collapse an exact doubled reply from a hosted agent (e.g. duplicated output_text.done replay)."""
    if not isinstance(text, str):
        return text
    stripped = text.strip()
    if len(stripped) < 80:
        return text
    if isinstance(output, list):
        parts = []
        for item in output:
            if not isinstance(item, dict) or item.get("type") != "message":
                continue
            for content in item.get("content") or ():
                if isinstance(content, dict) and content.get("type") == "output_text":
                    part_text = content.get("text")
                    if isinstance(part_text, str) and part_text.strip():
                        parts.append(part_text.strip())
        if len(parts) >= 2 and len(parts[0]) >= 40 and all(part == parts[0] for part in parts):
            for sep in ("", "\n", "\n\n"):
                if stripped == sep.join(parts):
                    return parts[0]
    midpoint, remainder = divmod(len(stripped), 2)
    if remainder == 0 and midpoint >= 40 and stripped[:midpoint] == stripped[midpoint:]:
        return stripped[:midpoint]
    for sep in ("\r\n\r\n", "\n\n", "\r\n", "\n"):
        remaining = len(stripped) - len(sep)
        if remaining >= 160 and remaining % 2 == 0:
            half_len = remaining // 2
            if stripped[half_len:half_len + len(sep)] == sep and stripped[:half_len] == stripped[half_len + len(sep):]:
                return stripped[:half_len]
    return text


def effective_tool_bindings(agent):
    """Return explicit tool bindings, or derive fixed flagship template bindings when agents.json omits them."""
    tools = agent.get("tools") or {}
    if tools or agent.get("preview"):
        return tools
    template_id = agent.get("template_id") or agent.get("id")
    template = TEMPLATES.get(template_id)
    if template and template.get("tools") and agent.get("agent"):
        bindings = {tool["name"]: agent["agent"] for tool in template["tools"]}
        if agent.get("agent_kind", "hosted") != "prompt":
            bindings["search_policy_guidance"] = agent["agent"]
        return bindings
    return tools


def wants_event_stream(request):
    """True when the caller accepts Server-Sent Events in its Accept header."""
    for part in request.headers.get("accept", "").split(","):
        media, *params = part.split(";")
        if media.strip().lower() != "text/event-stream":
            continue
        for param in params:
            key, _, value = param.partition("=")
            if key.strip().lower() == "q":
                try:
                    if float(value.strip()) <= 0:
                        return False
                except ValueError:
                    pass
        return True
    return False


def format_sse(event, data):
    return f"event: {event}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"


class _SlotLease:
    """Guarantees an acquired RateGate concurrency slot is released at most once."""

    def __init__(self, slots):
        self._slots = slots
        self._released = False

    def release(self):
        if not self._released:
            self._released = True
            self._slots.release()


class ChatReviews:
    """Stateless chat turns: POST /api/reviews admission, validation, and one bounded Foundry Responses call."""

    STREAM_KEEPALIVE_SECONDS = 15.0

    def __init__(self, settings, registry, gateway, created_agents, gate, budgets, limits=None, *, availability):
        self.settings, self.registry, self.gateway = settings, registry, gateway
        self.created_agents, self.gate, self.budgets = created_agents, gate, budgets
        self.availability = availability
        self.limits = limits or UsageLimits(settings.daily_turns_per_caller, settings.daily_turns_per_lab)
        # Warm-ups make no model call, so they have their own small budget instead of taking chat slots.
        self.warm_gate = RateGate(per_minute=10, concurrent=1)

    def deployment_for(self, agent):
        """The model deployment a turn will use, or None for a prebuilt agent that doesn't declare one in agents.json."""
        if agent.get("preview"):
            return self.settings.creation.model_for(agent["model_profile"])
        return agent.get("model")

    async def admit(self, request: Request):
        # Checked before taking a rate slot so forged or cross-site requests cannot use up the global budget.
        if not request_allowed(request, self.settings.origins):
            return self.error(request, 403, "request_not_allowed")
        # Paused or out of daily turns: refuse before the rate gate so a refused caller doesn't use up its window.
        if self.settings.paused:
            return self.error(request, 503, PAUSED_CODE)
        denial = self.limits.check(caller_key(self.settings.entra_auth, request))
        if denial is not None:
            return self.limit_error(request, denial)
        if not self.gate.try_admit():
            return self.busy(request)
        await self.gate.slots.acquire()
        lease = _SlotLease(self.gate.slots)
        try:
            response = await self.execute(request, lease)
        except BaseException:
            lease.release()
            raise
        if not isinstance(response, StreamingResponse):
            lease.release()
        return response

    @staticmethod
    def busy(request, retry_after=60):
        # A busy answer means no model call ran, so the turn goes back to the day's budget.
        ChatReviews.refund_turn(request)
        return api_error(request, 429, "busy", retry_after=retry_after)

    @staticmethod
    def error(request, status, code):
        return api_error(request, status, code)

    @staticmethod
    def limit_error(request, denial):
        return api_error(request, 429, denial.code, retry_after=denial.retry_after)

    def charge_turn(self, request):
        """Count this turn in the daily budget after it passed validation. Returns a refusal response, or None."""
        charge = self.limits.try_charge(caller_key(self.settings.entra_auth, request))
        if isinstance(charge, Denial):
            return self.limit_error(request, charge)
        request.state.turn_charge = (self.limits, charge)
        return None

    @staticmethod
    def refund_turn(request):
        held = getattr(getattr(request, "state", None), "turn_charge", None)
        if isinstance(held, tuple):
            request.state.turn_charge = None
            limits, charge = held
            limits.refund(charge)

    async def read_json(self, request):
        """Return (data, None) for a bounded JSON body, or (None, error response)."""
        try:
            body = await read_json_body(request, MAX_REQUEST_BYTES)
        except RequestRejected as problem:
            return None, self.error(request, problem.status, problem.code)
        try:
            return json.loads(body), None
        except (ValueError, UnicodeError):
            return None, self.error(request, 400, "invalid_request")

    async def resolve(self, request, agent_id):
        """Return (agent, None) for a configured or ready created agent, or (None, error response)."""
        if PREVIEW_ID.fullmatch(agent_id):
            if not self.settings.library_preview_enabled:
                return None, self.error(request, 503, "library_preview_disabled")
            agent = preview_agent(agent_id, self.settings.unfinished_agents)
            return (agent, None) if agent is not None else (None, self.error(request, 400, "invalid_request"))
        registry = await self.availability.snapshot(request)
        if registry is None:
            return None, self.error(request, 503, "availability_unavailable")
        agent = registry.get(agent_id)
        return (agent, None) if agent is not None else (None, self.error(request, 409, "agent_disabled"))

    async def routing_registry(self, request):
        registry = await self.availability.snapshot(request)
        if registry is None:
            return None, self.error(request, 503, "availability_unavailable")
        specialists = eligible_specialists(registry)
        if len(specialists) < 2:
            return None, self.error(request, 409, "auto_route_unavailable")
        return {agent["id"]: agent for agent in specialists}, None

    async def warm(self, request: Request):
        """POST /api/warm: start a hosted agent's session in the background so the chat's first turn skips the cold start."""
        if not request_allowed(request, self.settings.origins):
            return self.error(request, 403, "request_not_allowed")
        data, rejection = await self.read_json(request)
        if rejection is not None:
            return rejection
        if (not isinstance(data, dict) or set(data) != {"agent_id", "thread"}
                or not isinstance(data["agent_id"], str) or not isinstance(data["thread"], str)
                or not THREAD.fullmatch(data["thread"])):
            return self.error(request, 400, "invalid_request")
        agent_id = data["agent_id"]
        if agent_id != AUTO_AGENT_ID and agent_id not in self.registry:
            return self.error(request, 400, "invalid_request")
        if self.settings.mode == "preview" and agent_id == AUTO_AGENT_ID and not auto_route_enabled(self.registry):
            return self.error(request, 400, "invalid_request")
        warm_session = getattr(self.gateway, "warm_session", None)
        if self.settings.mode != "private" or not self.settings.session_warm or warm_session is None or self.settings.paused:
            return JSONResponse({"status": "skipped"}, status_code=202)
        if not self.warm_gate.try_admit():
            return self.busy(request, 60)
        async with self.warm_gate.slots:
            if agent_id == AUTO_AGENT_ID:
                registry, rejection = await self.routing_registry(request)
                if rejection is not None:
                    return rejection
                target = fallback_target(registry)
            else:
                target, rejection = await self.resolve(request, agent_id)
                if rejection is not None:
                    return rejection
            return JSONResponse({"status": warm_session(target, data["thread"])}, status_code=202)

    async def execute(self, request: Request, lease=None):
        data, rejection = await self.read_json(request)
        if rejection is not None:
            return rejection
        prompt = chat_prompt(data, self.registry)
        if prompt is None:
            return self.error(request, 400, "invalid_request")
        if self.settings.mode == "preview":
            if data["agent_id"] == AUTO_AGENT_ID and not auto_route_enabled(self.registry):
                return self.error(request, 400, "invalid_request")
            return self.error(request, 503, "preview_only")
        if data["agent_id"] == AUTO_AGENT_ID:
            if data.get("model") is not None:
                return self.error(request, 400, "invalid_request")
            registry, rejection = await self.routing_registry(request)
            if rejection is not None:
                return rejection
            if (refusal := self.charge_turn(request)) is not None:
                return refusal
            if wants_event_stream(request):
                request_id = request.state.request_id
                return StreamingResponse(
                    self.stream_respond(request, None, prompt, data.get("thread"), lease=lease, registry=registry),
                    media_type="text/event-stream",
                    headers={"X-Correlation-ID": request_id, "X-Accel-Buffering": "no"},
                    background=BackgroundTask(lease.release) if lease is not None else None,
                )
            return await self.respond_auto(request, prompt, data.get("thread"), registry=registry)
        requested_model = data.get("model")
        if requested_model is not None and (
                not PREVIEW_ID.fullmatch(data["agent_id"]) or requested_model not in self.settings.benchmark_models):
            return self.error(request, 400, "invalid_request")
        agent, rejection = await self.resolve(request, data["agent_id"])
        if rejection is not None:
            return rejection
        if (refusal := self.charge_turn(request)) is not None:
            return refusal
        deployment, template_id = self.deployment_for(agent), agent.get("template_id")
        if not agent.get("preview"):
            wait = self.budgets.try_admit(deployment, template_id, input_tokens=estimate_input_tokens(prompt))
            if wait:
                LOGGER.info(json.dumps({"event": "workbench_model_busy", "deployment": deployment,
                                        "template_id": template_id, "retry_after": wait}))
                return self.busy(request, wait)
        if wants_event_stream(request):
            request_id = request.state.request_id
            return StreamingResponse(
                self.stream_respond(request, agent, prompt, data.get("thread"), model=requested_model, lease=lease),
                media_type="text/event-stream",
                headers={"X-Correlation-ID": request_id, "X-Accel-Buffering": "no"},
                background=BackgroundTask(lease.release) if lease is not None else None,
            )
        return await self.respond(request, agent, prompt, data.get("thread"), model=requested_model)

    def _call_options(self, agent, deployment, thread, usage, model=None, on_event=None, routing_mode=None):
        options = {"thread": thread, "usage": usage}
        if on_event is not None:
            options["on_event"] = on_event
        if routing_mode is not None and isinstance(self.gateway, FoundryGateway):
            options["routing_mode"] = routing_mode
        if agent.get("preview"):
            if model is not None:
                options["model"] = model

            def admit_model_call(payload):
                wait = self.budgets.try_admit(
                    deployment, agent["template_id"],
                    input_tokens=estimate_input_tokens(payload),
                )
                if wait:
                    LOGGER.info(json.dumps({
                        "event": "workbench_model_busy", "deployment": deployment,
                        "template_id": agent["template_id"], "retry_after": wait,
                    }))
                    raise ModelBudgetWait(wait)

            options["admit_model_call"] = admit_model_call
        return options

    @staticmethod
    def _build_timings(total_ms, *, triage_ms=None, specialist_ms=None, specialists=None):
        timings = {"total_ms": max(0, int(total_ms))}
        if triage_ms is not None:
            timings["triage_ms"] = max(0, int(triage_ms))
        if specialist_ms is not None:
            timings["specialist_ms"] = max(0, int(specialist_ms))
        if specialists:
            timings["specialists"] = specialists
        return timings

    @staticmethod
    def _record_turn_timings(request, *, triage_ms=None, specialist_ms=None):
        if request is None or not hasattr(request, "state"):
            return
        fields = dict(getattr(request.state, "turn_timings", None) or {})
        if triage_ms is not None:
            fields["triage_ms"] = max(0, int(triage_ms))
        if specialist_ms is not None:
            fields["specialist_ms"] = max(0, int(specialist_ms))
        if fields:
            request.state.turn_timings = fields

    @staticmethod
    def _record_turn_agent(request, agent):
        """Name the agent that answers this turn in the request log, so per-agent health can be queried (#742)."""
        if request is None or not hasattr(request, "state") or not isinstance(agent, dict) or not agent.get("agent"):
            return
        kind = "preview" if agent.get("preview") else agent.get("agent_kind") or "hosted"
        request.state.turn_agent = {"agent": agent["agent"], "agent_kind": kind}

    @staticmethod
    def _finalize_result(
        request_id, started, agent, deployment, usage, status, text, output,
        *, routing=None, triage_ms=None, specialist_ms=None,
    ):
        if status != "completed" or not isinstance(text, str) or not text.strip():
            return None, "incomplete_response"
        if len(text) > 100000 or len(json.dumps(output).encode("utf-8")) > 524288:
            return None, "response_too_large"
        receipts = execution_receipts(output, effective_tool_bindings(agent))
        if len(receipts) > 32 or any(len(receipt["output"] or "") > 100000 for receipt in receipts):
            return None, "response_too_large"
        sources = extract_sources(output, receipts)
        if agent.get("template_id") == PROMPT_ONLY_ID and CREATED_ID.fullmatch(agent["id"]):
            cleaned = collapse_duplicate_prompt_reply(text)
            if cleaned != text:
                LOGGER.info(json.dumps({"event": "workbench_prompt_reply_duplicate_collapsed"}))
                text = cleaned
        elif not agent.get("preview") and not CREATED_ID.fullmatch(agent["id"]):
            cleaned = collapse_duplicate_hosted_reply(text, output)
            if cleaned != text:
                LOGGER.info(json.dumps({
                    "event": "workbench_hosted_reply_duplicate_collapsed",
                    "agent": agent.get("agent"),
                }))
                text = cleaned
        elapsed_ms = max(0, round((time.monotonic() - started) * 1000))
        effective_triage_ms = triage_ms
        if effective_triage_ms is None and isinstance(routing, dict) and isinstance(routing.get("triage_ms"), int):
            effective_triage_ms = routing["triage_ms"]
        result = {"request_id": request_id, "status": status, "agent": agent["agent"],
                  "text": text, "receipts": receipts, "sources": sources, "elapsed_ms": elapsed_ms,
                  "timings": ChatReviews._build_timings(
                      elapsed_ms, triage_ms=effective_triage_ms, specialist_ms=specialist_ms,
                  ),
                  "usage": summarize_usage(usage)}
        if routing is not None:
            result["routing"] = routing
        if deployment and usage:
            result["model_observation"] = model_observation(deployment, usage)
        return result, None

    @staticmethod
    def _classify_failure(request, problem):
        if isinstance(problem, ModelBudgetWait):
            ChatReviews.refund_turn(request)
            return 429, "busy", problem.retry_after
        if isinstance(problem, StreamTooLargeError):
            return 502, "response_too_large", None
        if isinstance(problem, TimeoutError):
            record_request_failure(request, problem, "foundry")
            return 504, "timeout", None
        record_request_failure(request, problem, "foundry")
        if is_content_filter_error(problem):
            return 400, "content_filtered", None
        if getattr(problem, "status_code", None) == 429:
            ChatReviews.refund_turn(request)
            return 429, "busy", retry_after_seconds(problem)
        return 502, "backend_unavailable", None

    @staticmethod
    def _clarify_result(request_id, started, decision):
        triage_usage = list(decision.usage)
        elapsed_ms = max(0, round((time.monotonic() - started) * 1000))
        result = {
            "request_id": request_id,
            "status": "completed",
            "agent": AUTO_AGENT_ID,
            "text": decision.clarify_text,
            "receipts": [],
            "elapsed_ms": elapsed_ms,
            "timings": ChatReviews._build_timings(elapsed_ms, triage_ms=decision.elapsed_ms),
            "usage": summarize_usage(triage_usage),
            "routing": decision.public_payload(),
        }
        if decision.triage_model and triage_usage:
            result["model_observation"] = model_observation(decision.triage_model, triage_usage)
        return result

    @staticmethod
    def _join_labels(labels):
        if len(labels) <= 1:
            return labels[0] if labels else ""
        if len(labels) == 2:
            return f"**{labels[0]}** and **{labels[1]}**"
        head = ", ".join(f"**{label}**" for label in labels[:-1])
        return f"{head}, and **{labels[-1]}**"

    @staticmethod
    def _join_plain_labels(labels):
        if len(labels) <= 1:
            return labels[0] if labels else ""
        if len(labels) == 2:
            return f"{labels[0]} and {labels[1]}"
        return f"{', '.join(labels[:-1])}, and {labels[-1]}"

    @classmethod
    def _scope_multi_prompt(cls, prompt, target, targets):
        others = [item["label"] for item in targets if item["id"] != target["id"]]
        if not others:
            return prompt
        other_labels = cls._join_plain_labels(others)
        verb = "is" if len(others) == 1 else "are"
        directive = (
            f"[Parallel specialist coordination: You are {target['label']}. "
            f"{other_labels} {verb} handling the other domain(s) of this request in parallel. "
            f"Answer ONLY the parts within {target['label']}'s scope; do not triage issues or draft a full reply for "
            f"the other specialist's domain(s).]"
        )
        if isinstance(prompt, str):
            return f"{directive}\n\n{prompt}"
        if isinstance(prompt, list):
            scoped = [dict(item) if isinstance(item, dict) else item for item in prompt]
            for index in range(len(scoped) - 1, -1, -1):
                entry = scoped[index]
                if isinstance(entry, dict) and entry.get("role") == "user" and isinstance(entry.get("content"), str):
                    scoped[index] = {**entry, "content": f"{directive}\n\n{entry['content']}"}
                    return scoped
            scoped.append({"role": "user", "content": directive})
            return scoped
        return prompt

    def _admit_multi_targets(self, targets, prompt):
        estimated_tokens = estimate_input_tokens(prompt)
        requests = [
            (self.deployment_for(target), target.get("template_id"), estimated_tokens)
            for target in targets
        ]
        wait = self.budgets.try_admit_many(requests)
        if wait:
            deployments = sorted({dep for dep, _, _ in requests if dep})
            LOGGER.info(json.dumps({"event": "workbench_model_busy", "deployments": deployments,
                                    "template_ids": [target.get("template_id") for target in targets],
                                    "retry_after": wait}))
            return wait
        return 0

    async def _run_multi_specialists(self, request_id, started, decision, prompt, thread=None):
        targets = decision.targets or (decision.target,)

        async def run_branch(target):
            branch_started = time.monotonic()
            branch_usage = []
            deployment = self.deployment_for(target)
            call = self.gateway.preview if target.get("preview") else self.gateway.review
            options = self._call_options(target, deployment, thread, branch_usage, routing_mode="multi")
            scoped_prompt = self._scope_multi_prompt(prompt, target, targets)
            try:
                status, text, output = await call(target, scoped_prompt, **options)
            except Exception as problem:
                branch_elapsed_ms = max(0, round((time.monotonic() - branch_started) * 1000))
                return target, deployment, branch_usage, None, None, None, branch_elapsed_ms, problem
            branch_elapsed_ms = max(0, round((time.monotonic() - branch_started) * 1000))
            return target, deployment, branch_usage, status, text, output, branch_elapsed_ms, None

        specialist_started = time.monotonic()
        async with asyncio.timeout(self.settings.timeout):
            outcomes = await asyncio.gather(*(run_branch(target) for target in targets), return_exceptions=True)
        specialist_ms = max(0, round((time.monotonic() - specialist_started) * 1000))

        sections = []
        merged_receipts = []
        merged_source_groups = []
        merged_usage = []
        deployments = set()
        specialist_timings = []
        succeeded = 0
        first_error = None
        for target, outcome in zip(targets, outcomes, strict=True):
            if isinstance(outcome, BaseException):
                # gather(return_exceptions=True) also returns a cancelled branch as a result rather than raising it.
                problem = outcome if isinstance(outcome, Exception) else RuntimeError("specialist_cancelled")
                LOGGER.warning(json.dumps({"event": "workbench_multi_specialist_failed", "specialist": target["id"],
                                           "error_type": type(outcome).__name__}))
                if first_error is None:
                    first_error = problem
                specialist_timings.append({
                    "id": target["id"],
                    "label": target["label"],
                    "elapsed_ms": specialist_ms,
                    "status": "failed",
                })
                sections.append(
                    f"### {target['label']}\n\n_Unavailable during this turn; ask this specialist directly if needed._"
                )
                continue
            _, deployment, branch_usage, status, text, output, branch_elapsed_ms, branch_error = outcome
            if branch_error is not None:
                LOGGER.warning(json.dumps({"event": "workbench_multi_specialist_failed", "specialist": target["id"],
                                           "error_type": type(branch_error).__name__}))
                if first_error is None:
                    first_error = branch_error
                specialist_timings.append({
                    "id": target["id"],
                    "label": target["label"],
                    "elapsed_ms": branch_elapsed_ms,
                    "status": "failed",
                })
                sections.append(
                    f"### {target['label']}\n\n_Unavailable during this turn; ask this specialist directly if needed._"
                )
                continue
            if deployment:
                deployments.add(deployment)
            merged_usage.extend(branch_usage)
            if status != "completed" or not isinstance(text, str) or not text.strip():
                specialist_timings.append({
                    "id": target["id"],
                    "label": target["label"],
                    "elapsed_ms": branch_elapsed_ms,
                    "status": "incomplete",
                })
                sections.append(
                    f"### {target['label']}\n\n_Did not return a complete answer during this turn._"
                )
                continue
            if len(json.dumps(output).encode("utf-8")) > 524288:
                return None, "response_too_large"
            branch_receipts = execution_receipts(output, effective_tool_bindings(target))
            merged_receipts.extend(branch_receipts)
            merged_source_groups.append(extract_sources(output, branch_receipts))
            if not target.get("preview") and not CREATED_ID.fullmatch(target["id"]):
                cleaned = collapse_duplicate_hosted_reply(text, output)
                if cleaned != text:
                    text = cleaned
            specialist_timings.append({
                "id": target["id"],
                "label": target["label"],
                "elapsed_ms": branch_elapsed_ms,
                "status": "completed",
            })
            sections.append(f"### {target['label']}\n\n{text.strip()}")
            succeeded += 1

        if succeeded == 0:
            if first_error is not None:
                raise first_error
            return None, "incomplete_response"

        labels = [target["label"] for target in targets]
        header = f"**Multi-specialist review** — coordinated across {self._join_labels(labels)}."
        combined_text = header + "\n\n" + "\n\n---\n\n".join(sections)
        if (
            len(combined_text) > 100000
            or len(merged_receipts) > 32
            or any(len(receipt["output"] or "") > 100000 for receipt in merged_receipts)
        ):
            return None, "response_too_large"

        elapsed_ms = max(0, round((time.monotonic() - started) * 1000))
        result = {
            "request_id": request_id,
            "status": "completed",
            "agent": AUTO_AGENT_ID,
            "text": combined_text,
            "receipts": merged_receipts,
            "sources": merge_sources(merged_source_groups),
            "elapsed_ms": elapsed_ms,
            "timings": self._build_timings(
                elapsed_ms,
                triage_ms=decision.elapsed_ms,
                specialist_ms=specialist_ms,
                specialists=specialist_timings,
            ),
            "usage": summarize_usage(merged_usage),
            "routing": decision.public_payload(),
        }
        if len(deployments) == 1 and merged_usage:
            result["model_observation"] = model_observation(next(iter(deployments)), merged_usage)
        return result, None

    async def respond_auto(self, request, prompt, thread=None, *, registry):
        request_id = request.state.request_id
        started = time.monotonic()
        decision = await classify_and_route(
            prompt, registry=registry, settings=self.settings,
            gateway=self.gateway, budgets=self.budgets, request_id=request_id,
            timeout_seconds=self.settings.triage_timeout,
        )
        self._record_turn_timings(request, triage_ms=decision.elapsed_ms)
        if decision.action == "clarify":
            return JSONResponse(
                self._clarify_result(request_id, started, decision),
                headers={"X-Correlation-ID": request_id},
            )
        if decision.action == "multi":
            wait = self._admit_multi_targets(decision.targets, prompt)
            if wait:
                return self.busy(request, wait)
            try:
                result, error_code = await self._run_multi_specialists(request_id, started, decision, prompt, thread)
                if error_code is not None:
                    return self.error(request, 502, error_code)
                self._record_turn_timings(
                    request,
                    triage_ms=decision.elapsed_ms,
                    specialist_ms=result["timings"].get("specialist_ms"),
                )
                return JSONResponse(result, headers={"X-Correlation-ID": request_id})
            except Exception as problem:
                status_code, code, retry_after = self._classify_failure(request, problem)
                if retry_after is not None:
                    return self.busy(request, retry_after)
                return self.error(request, status_code, code)
        target = decision.target
        deployment, template_id = self.deployment_for(target), target.get("template_id")
        wait = self.budgets.try_admit(deployment, template_id, input_tokens=estimate_input_tokens(prompt))
        if wait:
            LOGGER.info(json.dumps({"event": "workbench_model_busy", "deployment": deployment,
                                    "template_id": template_id, "retry_after": wait}))
            return self.busy(request, wait)
        return await self.respond(
            request, target, prompt, thread,
            routing=decision.public_payload(), started=started, triage_ms=decision.elapsed_ms,
        )

    async def evaluation_agent(self, agent_id):
        """The configured or ready created agent a Lab evaluation may call, or None. Auto-route is not an agent."""
        agent = self.registry.get(agent_id)
        if agent is not None:
            return agent
        try:
            return await self.created_agents.resolve_agent(agent_id)
        except Exception:
            return None

    async def evaluation_turn(self, agent, prompt):
        """One fresh single-turn call for a Lab evaluation. Returns the reply and its usage records.

        The model-busy check runs first (a ModelBudgetWait means no call was made). Failures other than
        ModelBudgetWait are raised as they are; the caller classifies them and never logs their text.
        """
        deployment = self.deployment_for(agent)
        if not agent.get("preview"):
            wait = self.budgets.try_admit(deployment, agent.get("template_id"), input_tokens=estimate_input_tokens(prompt))
            if wait:
                raise ModelBudgetWait(wait)
        usage, started = [], time.monotonic()
        async with asyncio.timeout(self.settings.timeout):
            call = self.gateway.preview if agent.get("preview") else self.gateway.review
            options = self._call_options(agent, deployment, None, usage, routing_mode="single")
            if agent.get("simulation"):
                options["instructions"] = demo_policy(PROMPT_ONLY_ID) + agent["instructions"]
            status, text, output = await call(agent, prompt, **options)
        result, error_code = self._finalize_result("evaluation", started, agent, deployment, usage, status, text, output)
        if error_code is not None:
            raise EvaluationTurnFailed(error_code)
        return {"text": result["text"], "receipts": result["receipts"], "elapsed_s": result["elapsed_ms"] / 1000,
                "usage": usage, "deployment": deployment}

    async def respond(
        self, request, agent, prompt, thread=None, model=None,
        *, routing=None, started=None, triage_ms=None,
    ):
        request_id = request.state.request_id
        started = time.monotonic() if started is None else started
        usage = []
        deployment = model if model is not None else self.deployment_for(agent)
        self._record_turn_agent(request, agent)
        specialist_started = time.monotonic()
        routing_mode = routing.get("action") if isinstance(routing, dict) else "single"
        try:
            async with asyncio.timeout(self.settings.timeout):
                call = self.gateway.preview if agent.get("preview") else self.gateway.review
                options = self._call_options(agent, deployment, thread, usage, model=model, routing_mode=routing_mode)
                status, text, output = await call(agent, prompt, **options)
            specialist_ms = max(0, round((time.monotonic() - specialist_started) * 1000))
            self._record_turn_timings(request, triage_ms=triage_ms, specialist_ms=specialist_ms)
            result, error_code = self._finalize_result(
                request_id, started, agent, deployment, usage, status, text, output,
                routing=routing, triage_ms=triage_ms, specialist_ms=specialist_ms,
            )
            if error_code is not None:
                return self.error(request, 502, error_code)
            return JSONResponse(result, headers={"X-Correlation-ID": request_id})
        except Exception as problem:
            self._record_turn_timings(
                request,
                triage_ms=triage_ms,
                specialist_ms=max(0, round((time.monotonic() - specialist_started) * 1000)),
            )
            status_code, code, retry_after = self._classify_failure(request, problem)
            if retry_after is not None:
                return self.busy(request, retry_after)
            return self.error(request, status_code, code)

    async def stream_respond(self, request, agent, prompt, thread=None, model=None, lease=None, *, registry=None):
        request_id = request.state.request_id
        started = time.monotonic()
        usage = []
        queue = asyncio.Queue()
        done_sentinel = object()
        outcome = "cancelled"
        chunks = 0

        streamed_deltas = []
        active_preview = bool(agent.get("preview")) if isinstance(agent, dict) else False

        async def on_event(payload):
            event_type = payload.get("type") if isinstance(payload, dict) else None
            if event_type == "reset":
                streamed_deltas.clear()
            elif event_type == "delta" and isinstance(payload.get("text"), str):
                chunk = payload["text"]
                if not active_preview and streamed_deltas and len(chunk) >= 24:
                    accumulated = "".join(streamed_deltas)
                    if chunk == accumulated or (chunk.strip() and chunk.strip() == accumulated.strip()):
                        return
                streamed_deltas.append(chunk)
            await queue.put(("event", payload))

        async def run_turn():
            nonlocal active_preview
            triage_ms = None
            specialist_started = None
            try:
                target = agent
                routing = None
                if registry is not None:
                    await on_event({"type": "status", "phase": "routing", "detail": "Choosing the best specialist..."})
                    decision = await classify_and_route(
                        prompt, registry=registry, settings=self.settings,
                        gateway=self.gateway, budgets=self.budgets, request_id=request_id,
                        timeout_seconds=self.settings.triage_timeout,
                    )
                    triage_ms = decision.elapsed_ms
                    self._record_turn_timings(request, triage_ms=triage_ms)
                    routing = decision.public_payload()
                    await on_event({"type": "status", **decision.status_payload()})
                    if decision.action == "clarify":
                        clarify_result = self._clarify_result(request_id, started, decision)
                        await on_event({"type": "delta", "text": clarify_result["text"]})
                        await queue.put(("done", clarify_result))
                        return
                    if decision.action == "multi":
                        wait = self._admit_multi_targets(decision.targets, prompt)
                        if wait:
                            raise ModelBudgetWait(wait)
                        multi_result, error_code = await self._run_multi_specialists(
                            request_id, started, decision, prompt, thread,
                        )
                        if error_code is not None:
                            await queue.put(("error", {"error": error_code, "request_id": request_id, "status": 502}))
                        else:
                            self._record_turn_timings(
                                request,
                                triage_ms=triage_ms,
                                specialist_ms=multi_result["timings"].get("specialist_ms"),
                            )
                            await on_event({"type": "delta", "text": multi_result["text"]})
                            await queue.put(("done", multi_result))
                        return
                    target = decision.target
                    active_preview = bool(target.get("preview"))
                    deployment = self.deployment_for(target)
                    template_id = target.get("template_id")
                    wait = self.budgets.try_admit(deployment, template_id, input_tokens=estimate_input_tokens(prompt))
                    if wait:
                        LOGGER.info(json.dumps({"event": "workbench_model_busy", "deployment": deployment,
                                                "template_id": template_id, "retry_after": wait}))
                        raise ModelBudgetWait(wait)
                else:
                    active_preview = bool(target.get("preview"))
                    deployment = model if model is not None else self.deployment_for(target)
                self._record_turn_agent(request, target)
                specialist_started = time.monotonic()
                routing_mode = routing.get("action") if isinstance(routing, dict) else "single"
                async with asyncio.timeout(self.settings.timeout):
                    call = self.gateway.preview if target.get("preview") else self.gateway.review
                    options = self._call_options(
                        target, deployment, thread, usage, model=model, on_event=on_event, routing_mode=routing_mode,
                    )
                    status, text, output = await call(target, prompt, **options)
                specialist_ms = max(0, round((time.monotonic() - specialist_started) * 1000))
                self._record_turn_timings(request, triage_ms=triage_ms, specialist_ms=specialist_ms)
                result, error_code = self._finalize_result(
                    request_id, started, target, deployment, usage, status, text, output,
                    routing=routing, triage_ms=triage_ms, specialist_ms=specialist_ms,
                )
                if error_code is not None:
                    await queue.put(("error", {"error": error_code, "request_id": request_id, "status": 502}))
                else:
                    if not target.get("preview") and streamed_deltas:
                        streamed_text = "".join(streamed_deltas)
                        if (
                            streamed_text.strip() != result["text"].strip()
                            and collapse_duplicate_hosted_reply(streamed_text) == result["text"]
                        ):
                            await queue.put(("event", {"type": "reset"}))
                            await queue.put(("event", {"type": "delta", "text": result["text"]}))
                    await queue.put(("done", result))
            except Exception as problem:
                if specialist_started is not None:
                    self._record_turn_timings(
                        request,
                        triage_ms=triage_ms,
                        specialist_ms=max(0, round((time.monotonic() - specialist_started) * 1000)),
                    )
                status_code, code, retry_after = self._classify_failure(request, problem)
                payload = {"error": code, "request_id": request_id, "status": status_code}
                if retry_after is not None:
                    payload["retry_after"] = retry_after
                await queue.put(("error", payload))
            finally:
                await queue.put((done_sentinel, None))

        worker = asyncio.create_task(run_turn())
        try:
            yield format_sse("start", {"request_id": request_id})
            while True:
                try:
                    kind, payload = await asyncio.wait_for(queue.get(), timeout=self.STREAM_KEEPALIVE_SECONDS)
                except TimeoutError:
                    yield ": keepalive\n\n"
                    continue
                if kind is done_sentinel:
                    break
                if kind == "event":
                    event_type = payload["type"]
                    if event_type == "delta":
                        chunks += 1
                        yield format_sse("delta", {"text": payload["text"]})
                    elif event_type == "status":
                        yield format_sse("status", {k: v for k, v in payload.items() if k != "type"})
                    elif event_type == "reset":
                        yield format_sse("reset", {})
                elif kind == "done":
                    outcome = "completed"
                    yield format_sse("done", payload)
                elif kind == "error":
                    outcome = payload["error"]
                    yield format_sse("error", payload)
        finally:
            if not worker.done():
                worker.cancel()
                await asyncio.gather(worker, return_exceptions=True)
            if lease is not None:
                lease.release()
            LOGGER.info(json.dumps({
                "event": "workbench_review_stream",
                "request_id": request_id,
                "outcome": outcome,
                "chunks": chunks,
                **getattr(request.state, "turn_agent", {}),
                **getattr(request.state, "failure", {}),
                **getattr(request.state, "turn_timings", {}),
                "elapsed_ms": round((time.monotonic() - started) * 1000),
            }))


class DependencyMonitor:
    """Probe Foundry, Cosmos DB, and the MCP tool plane at startup, on demand, and every minute."""

    def __init__(self, settings, gateway, agents, history_store, mcp_plane=None, *, cooldown_seconds=5.0):
        self.settings = settings
        self.gateway, self.agents, self.history_store, self.mcp_plane = gateway, agents, history_store, mcp_plane
        self.cooldown_seconds = cooldown_seconds
        self._lock = asyncio.Lock()
        self._last_probe_monotonic = None
        self.status = {"status": "disabled" if settings.mode == "preview" else "starting"}

    @staticmethod
    async def check(operation, dependency, timings):
        """Run one probe. `timings` gets elapsed_ms plus anything the probe records, such as Foundry's steps."""
        started = time.monotonic()
        try:
            async with asyncio.timeout(15):
                await operation()
        except Exception as problem:
            timings["elapsed_ms"] = round((time.monotonic() - started) * 1000)
            error_type = type(problem).__name__
            timings.setdefault("error_type", error_type)
            LOGGER.warning(json.dumps({**timings, "event": "workbench_dependency_failed", "dependency": dependency,
                                       "error_type": error_type}))
            return "unavailable"
        timings["elapsed_ms"] = round((time.monotonic() - started) * 1000)
        return "ready"

    async def probe(self, *, respect_cooldown=False):
        async with self._lock:
            if (
                respect_cooldown
                and self._last_probe_monotonic is not None
                and (time.monotonic() - self._last_probe_monotonic) < self.cooldown_seconds
            ):
                return False
            foundry_timings, cosmos_timings, mcp_timings = {}, {}, {}
            foundry, cosmos, mcp = await asyncio.gather(
                self.check(lambda: self.gateway.check(self.agents, foundry_timings), "foundry", foundry_timings),
                self.check(self.history_store.check, "cosmos", cosmos_timings)
                if self.history_store is not None
                else asyncio.sleep(0, result="disabled"),
                self.check(lambda: self.mcp_plane.check(mcp_timings), "mcp", mcp_timings)
                if self.mcp_plane is not None
                else asyncio.sleep(0, result="disabled"),
            )
            checked_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            foundry_detail = {"elapsed_ms": foundry_timings.get("elapsed_ms"), "agents": list(foundry_timings.get("agents") or [])}
            if "token_ms" in foundry_timings:
                foundry_detail["token_ms"] = foundry_timings["token_ms"]
            if "read_ms" in foundry_timings:
                foundry_detail["read_ms"] = foundry_timings["read_ms"]
            if "error_type" in foundry_timings:
                foundry_detail["error_type"] = foundry_timings["error_type"]

            cosmos_detail = None
            if self.history_store is not None:
                cosmos_detail = {"elapsed_ms": cosmos_timings.get("elapsed_ms")}
                if "error_type" in cosmos_timings:
                    cosmos_detail["error_type"] = cosmos_timings["error_type"]

            mcp_detail = None
            if self.mcp_plane is not None:
                mcp_detail = {
                    "elapsed_ms": mcp_timings.get("elapsed_ms"),
                    "tool_count": mcp_timings.get("tool_count", 0),
                    "knowledge_mode": mcp_timings.get("knowledge_mode", self.mcp_plane.knowledge_search_mode),
                    "search_status": mcp_timings.get("search_status", "disabled"),
                    "restricted_search_status": mcp_timings.get("restricted_search_status", "disabled"),
                }
                if "search_ms" in mcp_timings:
                    mcp_detail["search_ms"] = mcp_timings["search_ms"]
                if "restricted_search_ms" in mcp_timings:
                    mcp_detail["restricted_search_ms"] = mcp_timings["restricted_search_ms"]
                if "error_type" in mcp_timings:
                    mcp_detail["error_type"] = mcp_timings["error_type"]

            overall = (
                "ready"
                if foundry == "ready" and cosmos in {"ready", "disabled"} and mcp in {"ready", "disabled"}
                else "degraded"
            )
            self.status = {
                "status": overall,
                "foundry": foundry,
                "cosmos": cosmos,
                "mcp": mcp,
                "checked_at": checked_at,
                "foundry_detail": foundry_detail,
                "cosmos_detail": cosmos_detail,
                "mcp_detail": mcp_detail,
            }
            self._last_probe_monotonic = time.monotonic()
            durations = {
                "foundry_ms": foundry_timings.get("elapsed_ms"),
                "foundry_token_ms": foundry_timings.get("token_ms"),
                "foundry_read_ms": foundry_timings.get("read_ms"),
                "cosmos_ms": cosmos_timings.get("elapsed_ms"),
                "mcp_ms": mcp_timings.get("elapsed_ms"),
                "mcp_search_ms": mcp_timings.get("search_ms"),
            }
            LOGGER.info(json.dumps({
                "event": "workbench_dependencies",
                "status": overall,
                "foundry": foundry,
                "cosmos": cosmos,
                "mcp": mcp,
                "checked_at": checked_at,
                **{name: value for name, value in durations.items() if value is not None},
            }))
            return True

    async def monitor(self, stopped):
        while not stopped.is_set():
            try:
                await asyncio.wait_for(stopped.wait(), timeout=60)
            except TimeoutError:
                await self.probe()


def create_app(
    settings=None,
    gateway=None,
    history_store=None,
    publisher=None,
    voice_live=None,
    mcp_plane=None,
    telemetry=None,
):
    settings = settings or Settings.from_env()
    settings.validate()
    agents = load_agents(settings.agents_path, settings.prebuilt_agent_models)
    known_agents = {agent["id"] for agent in agents}
    if not settings.visible_agents or not set(settings.visible_agents) <= known_agents:
        raise ValueError("WORKBENCH_VISIBLE_AGENTS must name configured agents")
    agents = [agent for agent in agents if agent["id"] in settings.visible_agents]
    registry = {agent["id"]: agent for agent in agents}
    default_agent = settings.default_agent or settings.visible_agents[0]
    if default_agent not in registry:
        raise ValueError("WORKBENCH_DEFAULT_AGENT must name a visible agent")
    telemetry = telemetry if telemetry is not None else LabTelemetry.from_env()
    mcp_plane = mcp_plane or default_mcp_tool_plane(
        search_endpoint=settings.knowledge_search_endpoint,
        search_index=settings.knowledge_search_index,
        restricted_search_index=settings.knowledge_search_restricted_index,
        bearer_token_sha256=settings.mcp_token_sha256,
        telemetry=telemetry,
    )
    gateway = gateway or FoundryGateway(
        settings,
        mcp_plane=mcp_plane,
        telemetry=telemetry,
        ai_gateway_openai_base_url=settings.ai_gateway_openai_base_url,
        ai_gateway_token_scope=settings.ai_gateway_token_scope,
    )
    model_gate = RateGate(20, 4)
    model_budgets = ModelBudgets(settings.model_limits, measured_answer_tokens(SCORECARDS))
    usage_limits = UsageLimits(settings.daily_turns_per_caller, settings.daily_turns_per_lab)
    LOGGER.info(json.dumps({"event": "workbench_usage_limits", "paused": settings.paused,
                            "daily_turns_per_caller": settings.daily_turns_per_caller,
                            "daily_turns_per_lab": settings.daily_turns_per_lab}))
    cosmos_endpoint = os.getenv("WORKBENCH_COSMOS_ENDPOINT")
    if settings.mode == "private" and cosmos_endpoint and history_store is None:
        history_store = CosmosHistory(cosmos_endpoint)
    evaluation_container = os.getenv(RUNS_COSMOS_ENV, "").strip()
    evaluation_store = None
    if evaluation_container:
        if settings.mode != "private" or not cosmos_endpoint or settings.lab_evaluation_runs_dir:
            raise ValueError(f"{RUNS_COSMOS_ENV} requires private mode and WORKBENCH_COSMOS_ENDPOINT, "
                             "and cannot be combined with WORKBENCH_LAB_EVALUATION_RUNS_DIR")
        evaluation_store = CosmosEvaluationRuns(cosmos_endpoint, evaluation_container)

    created_agents = AgentCreations(settings, history_store, publisher)
    availability = AgentAvailability(settings, registry, created_agents)
    chat = ChatReviews(
        settings, registry, gateway, created_agents, model_gate, model_budgets, usage_limits, availability=availability,
    )
    design_loop = DesignLoop(settings, gateway, execution_receipts, retry_after_seconds, model_gate, model_budgets,
                             usage_limits)
    voice_live = voice_live or VoiceLiveService(settings, budgets=model_budgets, mcp_plane=mcp_plane)

    async def evaluable_agents():
        listed = [{**agent, "own": False} for agent in registry.values()]
        try:
            records = await created_agents.records()
        except Exception as problem:
            LOGGER.warning(json.dumps({"event": "workbench_lab_evaluation_agents_unavailable",
                                       "error_type": type(problem).__name__}))
            return listed
        return listed + [
            {**created_agents.catalog_agent(document), "model": document.get("model"),
             "template_id": document.get("template_id"), "own": True}
            for document in records if document["status"] == "ready"
        ]

    lab_evaluations = LabEvaluations(
        settings, list_agents=evaluable_agents, resolve_agent=chat.evaluation_agent, turn=chat.evaluation_turn,
        deployment_for=chat.deployment_for, uses_tools=lambda agent: bool(effective_tool_bindings(agent)),
        limits=usage_limits, telemetry=telemetry, durable_store=evaluation_store)
    dependencies = DependencyMonitor(settings, gateway, agents, history_store, mcp_plane)

    @asynccontextmanager
    async def lifespan(application):
        stopped = asyncio.Event()
        monitor = None
        try:
            if settings.mode == "private":
                await dependencies.probe()
                monitor = asyncio.create_task(dependencies.monitor(stopped))
            yield
        finally:
            stopped.set()
            if monitor is not None:
                monitor.cancel()
                await asyncio.gather(monitor, return_exceptions=True)
            if evaluation_store is not None:
                active_evaluation = lab_evaluations.active_run()
                if active_evaluation is not None:
                    if not active_evaluation.saving:
                        active_evaluation.task.cancel()
                    await asyncio.gather(active_evaluation.task, return_exceptions=True)
                await asyncio.to_thread(evaluation_store.close)
            await created_agents.close()
            await voice_live.close()
            await gateway.close()
            if history_store is not None:
                await history_store.close()
            mcp_plane.close()
            telemetry.shutdown()

    application = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    application.add_middleware(TrustedHostMiddleware, allowed_hosts=list(settings.hosts))
    # Registered before security_headers, which re-streams every response as chunks: compressing inside it
    # keeps minimum_size and Content-Length correct and leaves empty responses (304, HEAD) uncompressed.
    application.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=6)

    @application.middleware("http")
    async def security_headers(request, call_next):
        started = time.monotonic()
        request.state.request_id = str(uuid4())
        try:
            response = await call_next(request)
        except Exception as problem:
            if not request.url.path.startswith("/api/"):
                raise
            record_request_failure(request, problem, "application")
            request.state.error_code = "internal_error"
            response = JSONResponse({"error": "internal_error", "request_id": request.state.request_id}, status_code=500)
        is_event_stream = response.headers.get("content-type", "").lower().startswith("text/event-stream")
        cache_header = (
            "no-cache, no-store, no-transform"
            if is_event_stream
            else cache_policy(request.url.path, response.status_code)
        )
        response.headers.update({"Cache-Control": cache_header, **SECURITY_HEADERS})
        if settings.mode == "private":
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
            response.headers["X-Robots-Tag"] = "noindex, nofollow"
        if request.url.path.startswith("/api/"):
            response.headers["X-Correlation-ID"] = request.state.request_id
            route = getattr(request.scope.get("route"), "path", "unmatched")
            log = LOGGER.error if response.status_code >= 500 else LOGGER.info
            log(json.dumps({"event": "workbench_request", "request_id": request.state.request_id,
                "route": route, "method": request.method, "status": response.status_code,
                "outcome": getattr(request.state, "error_code", "completed" if response.status_code < 400 else "rejected"),
                **({} if is_event_stream else getattr(request.state, "turn_agent", {})),
                **getattr(request.state, "failure", {}),
                **getattr(request.state, "turn_timings", {}),
                "elapsed_ms": round((time.monotonic() - started) * 1000)}))
        return response

    @application.api_route("/healthz", methods=["GET", "HEAD"])
    async def health(request: Request):
        if request.method == "HEAD":
            return Response(status_code=200)
        return {"status": "ready", "mode": settings.mode}

    @application.get("/api/health/dependencies")
    async def dependency_health(refresh: bool = False):
        if settings.mode != "private":
            return JSONResponse(dependencies.status, status_code=503)
        probed_live = False
        if refresh:
            probed_live = await dependencies.probe(respect_cooldown=True)
        payload = {**dependencies.status, "probed_live": probed_live}
        return JSONResponse(payload, status_code=200 if payload["status"] == "ready" else 503)

    @application.get("/api/config")
    async def configuration(request: Request):
        enabled = await availability.snapshot(request)
        return {"mode": settings.mode, "title": settings.title,
            "agents": [{key: value for key, value in agent.items() if key != "model"} for agent in agents],
            "default_agent": default_agent,
            "auto_route": auto_route_config(enabled or {}),
            **({"agent_availability": availability.capability(request, enabled)} if settings.mode == "private" else {}),
            "max_characters": MAX_CHARACTERS, "max_request_bytes": MAX_REQUEST_BYTES,
            "max_history_turns": MAX_HISTORY_TURNS,
            "review_timeout_ms": round(settings.timeout * 1000) + 10000,
            "history_timeout_ms": HISTORY_TIMEOUT_MS,
            "history_enabled": history_store is not None,
            "history_scope": "owner" if settings.mode == "private" and settings.entra_auth.enabled else "shared",
            "retention_days": 30,
            "reviews_enabled": False,
            "agent_creation": created_agents.capabilities(request),
            "user": created_agents.signed_in_user(request),
            "library_preview": settings.library_preview_capability(),
            "lab_evaluations": {"enabled": settings.lab_evaluations_enabled and not settings.paused,
                                "cap_usd": settings.lab_evaluation_cap_usd},
            "budget_alerts": settings.mode == "private" and settings.budget_alerts,
            "session_warm": settings.mode == "private" and settings.session_warm and settings.session_reuse_seconds > 0,
            "foundry_portal": settings.foundry_portal,
            "observability_url": settings.observability_url,
            "ai_gateway_enabled": bool(settings.ai_gateway_openai_base_url),
            "mcp": mcp_plane.summary(),
            "web_search": {
                "document_assistant_enabled": settings.document_assistant_web_search_enabled,
                "allowed_domains": list(settings.document_assistant_web_search_allowed_domains),
            }}

    @application.get("/api/voice/config")
    async def voice_config():
        return voice_live.config()

    @application.websocket("/api/voice/session")
    async def voice_session(websocket: WebSocket):
        if settings.paused:
            await websocket.close(code=1013)
            return
        await voice_live.handle_websocket(websocket)

    extract_gate = RateGate(per_minute=30, concurrent=4)

    @application.post("/api/extract-document")
    async def extract_document(request: Request):
        if not request_allowed(request, settings.origins):
            return api_error(request, 403, "request_not_allowed")
        if not extract_gate.try_admit():
            return api_error(request, 429, "busy", retry_after=30)
        async with extract_gate.slots:
            content_type = request.headers.get("content-type", "")
            media_type = content_type.split(";")[0].strip().lower()
            if media_type == "multipart/form-data":
                limit = MAX_MULTIPART_BODY_BYTES
            elif media_type == "application/json":
                limit = MAX_JSON_BODY_BYTES
            else:
                return api_error(request, 415, "unsupported_media_type")
            try:
                body = bytes(await read_bounded_body(request, limit))
            except OverflowError:
                return api_error(
                    request, 413, "file_too_large", message="File exceeds the 2 MB upload limit."
                )
            except BodyReadTimeout:
                return api_error(request, 408, "request_timeout")
            try:
                if media_type == "multipart/form-data":
                    filename, raw = await asyncio.to_thread(parse_multipart_file, content_type, body)
                else:
                    filename, raw = await asyncio.to_thread(parse_json_file, body)
                return await asyncio.to_thread(extract_document_text, filename, raw)
            except DocumentExtractionError as problem:
                return api_error(
                    request, problem.status_code, problem.code, message=problem.message
                )

    application.add_api_route("/api/reviews", chat.admit, methods=["POST"])
    application.add_api_route("/api/warm", chat.warm, methods=["POST"])
    application.add_api_route("/api/agent-availability/{agent_id}", availability.update, methods=["PUT"])
    application.include_router(history_router(settings, registry, history_store, created_agents))
    application.include_router(created_agents.router)
    application.include_router(design_loop.router)
    application.include_router(mcp_router(settings, mcp_plane))
    application.include_router(AgentBundles(settings).router)
    application.include_router(recorded_answers_router(settings))
    application.include_router(lab_evaluations.router)
    application.include_router(experiments_router(settings, lab_reports=lab_evaluations.reports))
    application.mount("/", StaticFiles(directory=ROOT / "static", html=True, check_dir=False), name="static")
    return application
