"""Workbench environment configuration and built-in agent catalog."""

import base64
import json
import logging
import math
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse
from uuid import UUID

from agent_creation import CREATED_ID, CreationSettings
from agent_runtime.mcp_client import (
    validate_ai_gateway_openai_base_url,
    validate_token_scope,
)
from benchmark_core import pricing
from benchmark_suites import DEFAULT_TTL_DAYS as DEFAULT_SUITE_TTL_DAYS
from benchmark_suites import parse_ttl_days as parse_suite_ttl_days
from benchmark_suites import validate_ttl_days as validate_suite_ttl_days
from entra_auth import EntraAuthSettings
from foundry_reference import LINKED_ID
from intent_router import (
    AUTO_AGENT_ID,
    DEFAULT_TRIAGE_ROUTER_MODELS,
    MAX_TRIAGE_TIMEOUT_SECONDS,
    MIN_TRIAGE_TIMEOUT_SECONDS,
    TRIAGE_TIMEOUT_SECONDS,
    parse_triage_router_models,
)
from evaluation_text import DEFAULT_TTL_HOURS as DEFAULT_TEXT_TTL_HOURS, parse_ttl_hours, validate_ttl_hours
from lab_evaluations import (
    DEFAULT_ACTIVE_RUNS,
    DEFAULT_ACTIVE_RUNS_PER_CALLER,
    DEFAULT_RUN_CAP_USD,
    parse_run_cap,
    parse_run_slots,
    validate_run_cap,
    validate_run_slots,
)
from library_preview import (
    PREVIEW_AGENT,
    PREVIEW_ID,
)
from library_rules import DEPLOYMENT_NAME
from model_budget import validate_model_limits
from usage_limits import (
    DEFAULT_TURNS_PER_CALLER_PER_DAY,
    DEFAULT_TURNS_PER_LAB_PER_DAY,
    parse_daily_limit,
    validate_daily_limit,
)
from voice_live import DEFAULT_API_VERSION

ROOT = Path(__file__).resolve().parent
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_-]{0,63}\Z")
LOGGER = logging.getLogger("uvicorn.error")
MAX_CHARACTERS = 60000
MAX_HISTORY_TURNS = 10


# Idle time the Lab keeps a hosted session for, counted from its last use. It stays 5 minutes under the 30-minute
# session idle timeout the agents are published with, so the Lab never hands out a session Foundry already reclaimed.
DEFAULT_SESSION_REUSE_SECONDS = 25 * 60


FOUNDRY_SCOPE = "https://ai.azure.com/.default"


FOUNDRY_PROJECT_ID = re.compile(
    r"/subscriptions/([0-9a-fA-F-]{36})/resourceGroups/([A-Za-z0-9._()-]{1,90})"
    r"/providers/Microsoft\.CognitiveServices/accounts/([A-Za-z0-9-]{2,64})/projects/([A-Za-z0-9_-]{1,64})\Z")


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
    # Each router deployment's verified model list, which bounds a routed call's cost (WORKBENCH_ROUTER_MODELS).
    router_models: dict = field(default_factory=dict)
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
    lab_evaluation_run_slots: int = DEFAULT_ACTIVE_RUNS
    lab_evaluation_run_slots_per_caller: int = DEFAULT_ACTIVE_RUNS_PER_CALLER
    lab_evaluation_runs_dir: str = ""
    benchmark_suites_enabled: bool = False
    benchmark_suite_ttl_days: int = DEFAULT_SUITE_TTL_DAYS
    lab_evaluation_text_retention_enabled: bool = False
    lab_evaluation_text_ttl_hours: int = DEFAULT_TEXT_TTL_HOURS
    benchmark_drafting_enabled: bool = False
    lab_evaluation_quality_enabled: bool = False
    lab_evaluation_judge_deployment: str = ""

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
        router_models = pricing.parse_router_models(os.environ.get(pricing.ROUTER_MODELS_ENV))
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
        benchmark_suites = os.getenv("WORKBENCH_BENCHMARK_SUITES_ENABLED", "false")
        if benchmark_suites not in {"true", "false"}:
            raise ValueError("WORKBENCH_BENCHMARK_SUITES_ENABLED must be true or false")
        text_retention = os.getenv("WORKBENCH_LAB_EVALUATION_TEXT_RETENTION_ENABLED", "false")
        if text_retention not in {"true", "false"}:
            raise ValueError("WORKBENCH_LAB_EVALUATION_TEXT_RETENTION_ENABLED must be true or false")
        benchmark_drafting = os.getenv("WORKBENCH_BENCHMARK_DRAFTING_ENABLED", "false")
        if benchmark_drafting not in {"true", "false"}:
            raise ValueError("WORKBENCH_BENCHMARK_DRAFTING_ENABLED must be true or false")
        quality = os.getenv("WORKBENCH_LAB_EVALUATION_QUALITY_ENABLED", "false")
        if quality not in {"true", "false"}:
            raise ValueError("WORKBENCH_LAB_EVALUATION_QUALITY_ENABLED must be true or false")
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
               triage_router_models=triage_router_models, router_models=router_models,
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
               lab_evaluation_run_slots=parse_run_slots(os.getenv("WORKBENCH_LAB_EVALUATION_RUN_SLOTS"),
                                                        "WORKBENCH_LAB_EVALUATION_RUN_SLOTS", DEFAULT_ACTIVE_RUNS),
               lab_evaluation_run_slots_per_caller=parse_run_slots(
                   os.getenv("WORKBENCH_LAB_EVALUATION_RUN_SLOTS_PER_CALLER"),
                   "WORKBENCH_LAB_EVALUATION_RUN_SLOTS_PER_CALLER", DEFAULT_ACTIVE_RUNS_PER_CALLER),
               lab_evaluation_runs_dir=os.getenv("WORKBENCH_LAB_EVALUATION_RUNS_DIR", "").strip(),
               benchmark_suites_enabled=benchmark_suites == "true",
               benchmark_suite_ttl_days=parse_suite_ttl_days(os.getenv("WORKBENCH_BENCHMARK_SUITE_TTL_DAYS")),
               lab_evaluation_text_retention_enabled=text_retention == "true",
               lab_evaluation_text_ttl_hours=parse_ttl_hours(
                   os.getenv("WORKBENCH_LAB_EVALUATION_TEXT_TTL_HOURS"), "WORKBENCH_LAB_EVALUATION_TEXT_TTL_HOURS"),
               benchmark_drafting_enabled=benchmark_drafting == "true",
               lab_evaluation_quality_enabled=quality == "true",
               lab_evaluation_judge_deployment=os.getenv("WORKBENCH_LAB_EVALUATION_JUDGE_DEPLOYMENT", "").strip())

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
        validate_run_slots(self.lab_evaluation_run_slots, "WORKBENCH_LAB_EVALUATION_RUN_SLOTS")
        validate_run_slots(self.lab_evaluation_run_slots_per_caller, "WORKBENCH_LAB_EVALUATION_RUN_SLOTS_PER_CALLER")
        if not isinstance(self.lab_evaluation_runs_dir, str):
            raise ValueError("WORKBENCH_LAB_EVALUATION_RUNS_DIR must be a path")
        if type(self.benchmark_suites_enabled) is not bool:
            raise ValueError("Benchmark suite enablement must be a boolean")
        if self.benchmark_suites_enabled and not self.entra_auth.enabled:
            raise ValueError("WORKBENCH_BENCHMARK_SUITES_ENABLED requires WORKBENCH_ENTRA_AUTH_ENABLED=true, so every "
                             "saved suite is tied to a signed-in person")
        validate_suite_ttl_days(self.benchmark_suite_ttl_days)
        if type(self.lab_evaluation_text_retention_enabled) is not bool:
            raise ValueError("Lab evaluation text retention must be a boolean")
        # Kept text belongs to one signed-in person, so it needs Entra sign-in to tell owners apart.
        if self.lab_evaluation_text_retention_enabled and not self.entra_auth.enabled:
            raise ValueError("WORKBENCH_LAB_EVALUATION_TEXT_RETENTION_ENABLED requires WORKBENCH_ENTRA_AUTH_ENABLED=true")
        validate_ttl_hours(self.lab_evaluation_text_ttl_hours, "WORKBENCH_LAB_EVALUATION_TEXT_TTL_HOURS")
        if type(self.benchmark_drafting_enabled) is not bool:
            raise ValueError("Benchmark question drafting enablement must be a boolean")
        if self.benchmark_drafting_enabled and not (self.benchmark_suites_enabled and self.lab_evaluations_enabled):
            raise ValueError("WORKBENCH_BENCHMARK_DRAFTING_ENABLED requires WORKBENCH_BENCHMARK_SUITES_ENABLED=true and "
                             "WORKBENCH_LAB_EVALUATIONS_ENABLED=true: approved questions are saved as a suite, and "
                             "each person's drafting spend is capped at the run cost cap per day")
        validate_model_limits(self.model_limits)
        if type(self.lab_evaluation_quality_enabled) is not bool:
            raise ValueError("Lab evaluation quality scores enablement must be a boolean")
        judge = self.lab_evaluation_judge_deployment
        if not isinstance(judge, str) or (judge and (not DEPLOYMENT_NAME.fullmatch(judge)
                                                      or judge.lower().startswith("model-router"))):
            raise ValueError("WORKBENCH_LAB_EVALUATION_JUDGE_DEPLOYMENT must be a model deployment name, not a "
                             "model router")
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
        if not isinstance(self.router_models, dict):
            raise ValueError(f"{pricing.ROUTER_MODELS_ENV} must be a JSON object")
        pricing.parse_router_models(json.dumps({key: list(value) if isinstance(value, (list, tuple)) else value
                                                for key, value in self.router_models.items()}))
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
    if (CREATED_ID.fullmatch(agent["id"]) or PREVIEW_ID.fullmatch(agent["id"])
            or LINKED_ID.fullmatch(agent["id"]) or agent["id"] == AUTO_AGENT_ID):
        raise ValueError("The created-agent, linked-agent, library-preview, and auto-route identifier namespace is reserved")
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
