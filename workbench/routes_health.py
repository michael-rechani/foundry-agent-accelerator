"""Liveness, dependency probes, and the frontend configuration endpoint."""

import asyncio
import json
import time
from datetime import datetime, timezone

from agent_availability import AgentAvailability
from agent_creation import AgentCreations
from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse
from intent_router import auto_route_config
from lab_settings import LOGGER, MAX_CHARACTERS, MAX_HISTORY_TURNS, Settings
from mcp_tools import MCPToolPlane
from request_guard import MAX_REQUEST_BYTES

HISTORY_TIMEOUT_MS = 45000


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


def health_router(settings: Settings, dependencies: DependencyMonitor, agents, default_agent,
                  history_store, created_agents: AgentCreations, availability: AgentAvailability,
                  mcp_plane: MCPToolPlane) -> APIRouter:
    router = APIRouter()

    @router.api_route("/healthz", methods=["GET", "HEAD"])
    async def health(request: Request):
        if request.method == "HEAD":
            return Response(status_code=200)
        return {"status": "ready", "mode": settings.mode}

    @router.get("/api/health/dependencies")
    async def dependency_health(refresh: bool = False):
        if settings.mode != "private":
            return JSONResponse(dependencies.status, status_code=503)
        probed_live = False
        if refresh:
            probed_live = await dependencies.probe(respect_cooldown=True)
        payload = {**dependencies.status, "probed_live": probed_live}
        return JSONResponse(payload, status_code=200 if payload["status"] == "ready" else 503)

    @router.get("/api/config")
    async def configuration(request: Request):
        enabled, links = await availability.snapshot(request)
        return {"mode": settings.mode, "title": settings.title,
            "agents": [{key: value for key, value in agent.items() if key != "model"} for agent in agents],
            "default_agent": default_agent,
            "auto_route": auto_route_config(enabled or {}),
            **({"agent_availability": availability.capability(request, enabled, links)}
               if settings.mode == "private" else {}),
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

    return router


def availability_router(availability: AgentAvailability, evaluations) -> APIRouter:
    router = APIRouter()

    @router.put("/api/agent-availability/{agent_id}")
    async def update(request: Request, agent_id: str):
        return await availability.update(request, agent_id, evaluations)

    return router
