"""FastAPI application factory and Workbench service wiring."""

import asyncio
import json
import os
import re
import time
from contextlib import asynccontextmanager
from uuid import uuid4

from agent_availability import AgentAvailability
from agent_bundle import AgentBundles
from agent_creation import AgentCreations
from agent_scorecards import SCORECARDS
from benchmark_drafts import BenchmarkDrafts, drafting_gate
from benchmark_suites import BenchmarkSuites, CosmosSuites, FileSuites
from chat_reviews import ChatReviews, effective_tool_bindings, retry_after_seconds
from customer_endpoints import CustomerEndpoints
from design_loop import DesignLoop
from experiments_api import experiments_router
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from foundry_gateway import FoundryGateway
from history import CosmosHistory, history_router
from lab_evaluations import (
    RUNS_COSMOS_ENV,
    CosmosEvaluationRuns,
    LabEvaluations,
    runs_directory,
)
from lab_settings import LOGGER, ROOT, Settings, load_agents
from mcp_tools import default_mcp_tool_plane, mcp_router
from model_budget import ModelBudgets, measured_answer_tokens
from recorded_answers import recorded_answers_router
from request_guard import RateGate, record_request_failure
from routes_chat import chat_router
from routes_documents import document_router
from routes_health import DependencyMonitor, availability_router, health_router
from routes_voice import voice_router
from starlette.middleware.gzip import GZipMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from telemetry import LabTelemetry
from tool_receipts import execution_receipts
from usage_limits import UsageLimits
from voice_live import VoiceLiveService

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

    customer_endpoints = CustomerEndpoints.from_env(settings)
    suite_store = (CosmosSuites(evaluation_store) if evaluation_store is not None
                   else FileSuites(runs_directory(settings)))
    benchmark_suites = BenchmarkSuites(settings, suite_store)
    benchmark_drafts = BenchmarkDrafts(settings, gateway, drafting_gate(), model_budgets, usage_limits,
                                       resolve_agent=chat.evaluation_agent, retry_after_seconds=retry_after_seconds)
    design_loop.benchmark_drafts = benchmark_drafts
    benchmark_suites.drafting = benchmark_drafts.status_for
    lab_evaluations = LabEvaluations(
        settings, list_agents=evaluable_agents, **customer_endpoints.wrap(
            resolve_agent=chat.evaluation_agent, turn=chat.evaluation_turn, deployment_for=chat.deployment_for,
            uses_tools=lambda agent: bool(effective_tool_bindings(agent))),
        limits=usage_limits, telemetry=telemetry, durable_store=evaluation_store, foundry_gateway=gateway,
        foundry_budgets=model_budgets, suites=benchmark_suites)
    dependencies = DependencyMonitor(settings, gateway, agents, history_store, mcp_plane)

    @asynccontextmanager
    async def lifespan(application):
        stopped = asyncio.Event()
        monitor = None
        try:
            await lab_evaluations.recover()
            if settings.mode == "private":
                await dependencies.probe()
                monitor = asyncio.create_task(dependencies.monitor(stopped))
            yield
        finally:
            stopped.set()
            if monitor is not None:
                monitor.cancel()
                await asyncio.gather(monitor, return_exceptions=True)
            await lab_evaluations.shutdown()
            if evaluation_store is not None:
                await asyncio.to_thread(evaluation_store.close)
            await created_agents.close()
            await customer_endpoints.close()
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

    application.include_router(health_router(settings, dependencies, agents, default_agent, history_store,
                                             created_agents, availability, mcp_plane))
    application.include_router(voice_router(settings, voice_live))
    application.include_router(document_router(settings))
    application.include_router(chat_router(chat))
    application.include_router(availability_router(availability, lab_evaluations))
    application.include_router(history_router(settings, registry, history_store, created_agents, availability))
    application.include_router(created_agents.router)
    application.include_router(design_loop.router)
    application.include_router(mcp_router(settings, mcp_plane))
    application.include_router(AgentBundles(settings).router)
    application.include_router(recorded_answers_router(settings))
    application.include_router(customer_endpoints.router)
    application.include_router(lab_evaluations.router)
    application.include_router(benchmark_suites.router)
    application.include_router(experiments_router(settings, lab_reports=lab_evaluations.reports,
                                                  lab_comparison_reports=lab_evaluations.comparison_reports))
    application.mount("/", StaticFiles(directory=ROOT / "static", html=True, check_dir=False), name="static")
    return application
