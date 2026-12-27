"""Unified Private MCP Tool Plane (`POST /api/mcp`, `GET /api/mcp/tools`).

Single authoritative registry and execution plane shared across:
- Hosted Agents inside the private VNet (`POST /api/mcp` via Streamable HTTP JSON-RPC 2.0)
- Voice Live Realtime bridge (in-process direct dispatch through `MCPToolPlane`)
- Library Preview direct Responses loop (in-process direct dispatch through `MCPToolPlane`)
- Optional Azure API Management AI Gateway MCP facade (`/mcp` -> private `/api/mcp`)

Every tool is strictly read-only (`readOnlyHint: true`, `destructiveHint: false`,
`openWorldHint: false`) and returns verified sample-lookup/knowledge receipts bound to
the caller's runtime agent name.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import inspect
import json
import os
import re
import time
from typing import Any
from urllib import request as urllib_request

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from agent_runtime.demo_tools import PROMPT_ONLY_ID, TEMPLATE_IDS, create_demo_tools, create_knowledge_tools
from agent_runtime.mcp_client import (
    DEFAULT_RESTRICTED_SEARCH_INDEX,
    DEFAULT_SEARCH_INDEX,
    GENERAL_KNOWLEDGE_TEMPLATES,
    MCP_PROTOCOL_VERSION,
    RESTRICTED_KNOWLEDGE_TEMPLATES,
    SEARCH_API_VERSION,
    SEARCH_SCOPE,
    _acquire_bearer_token,
    can_access_restricted_knowledge,
    open_without_redirects,
    validate_search_endpoint,
    validate_search_index,
)
from request_guard import MAX_REQUEST_BYTES, RateGate, RequestRejected, api_error, read_json_body, request_allowed
from telemetry import LabTelemetry


MCP_SERVER_NAME = "foundry-agent-lab-mcp"
MCP_SERVER_VERSION = "1.0.0"
MCP_AGENT_NAME_PATTERN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\Z")
MCP_TOKEN_HASH_PATTERN = re.compile(r"[0-9a-f]{64}\Z")
MCP_ALLOWED_METHODS = frozenset({
    "initialize",
    "notifications/initialized",
    "ping",
    "tools/list",
    "tools/call",
})

# JSON-RPC 2.0 standard error codes
RPC_PARSE_ERROR = -32700
RPC_INVALID_REQUEST = -32600
RPC_METHOD_NOT_FOUND = -32601
RPC_INVALID_PARAMS = -32602


def _tool_input_schema(function) -> dict[str, Any]:
    names = list(inspect.signature(function).parameters)
    return {
        "type": "object",
        "properties": {name: {"type": "string"} for name in names},
        "required": names,
        "additionalProperties": False,
    }


def _mcp_tool_descriptor(function, template_ids: tuple[str, ...]) -> dict[str, Any]:
    return {
        "name": function.__name__,
        "description": inspect.getdoc(function) or "",
        "inputSchema": _tool_input_schema(function),
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        "_meta": {
            "templates": list(template_ids),
        },
    }


def _jsonrpc_ok(request_id: Any, result: dict[str, Any]) -> JSONResponse:
    return JSONResponse(
        {"jsonrpc": "2.0", "id": request_id, "result": result},
        status_code=200,
        headers={"MCP-Protocol-Version": MCP_PROTOCOL_VERSION},
    )


def _jsonrpc_error(request_id: Any, code: int, message: str, *, status_code: int = 200) -> JSONResponse:
    return JSONResponse(
        {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}},
        status_code=status_code,
        headers={"MCP-Protocol-Version": MCP_PROTOCOL_VERSION},
    )


class MCPToolPlane:
    """Shared read-only MCP tool registry and JSON-RPC 2.0 Streamable-HTTP dispatcher."""

    def __init__(
        self,
        *,
        search_endpoint: str = "",
        search_index: str = DEFAULT_SEARCH_INDEX,
        restricted_search_index: str = "",
        bearer_token_sha256: str = "",
        credential=None,
        search_opener=None,
        telemetry: LabTelemetry | None = None,
    ):
        self.search_endpoint = validate_search_endpoint(search_endpoint) if search_endpoint else ""
        self.search_index = validate_search_index(search_index) if search_index else DEFAULT_SEARCH_INDEX
        self.restricted_search_index = (
            validate_search_index(restricted_search_index, setting_name="KNOWLEDGE_SEARCH_RESTRICTED_INDEX")
            if restricted_search_index else ""
        )
        if bearer_token_sha256 and not MCP_TOKEN_HASH_PATTERN.fullmatch(bearer_token_sha256):
            raise ValueError("WORKBENCH_MCP_TOKEN_SHA256 must be a 64-character lowercase hex SHA-256 digest")
        self.bearer_token_sha256 = bearer_token_sha256
        self._credential = credential
        self._owns_credential = False
        self._search_opener = search_opener
        self._telemetry = telemetry if telemetry is not None else LabTelemetry.disabled()

    def _resolve_credential(self):
        if self._credential is None and self.search_endpoint:
            from azure.identity import DefaultAzureCredential

            self._credential = DefaultAzureCredential()
            self._owns_credential = True
        return self._credential

    def close(self) -> None:
        if self._owns_credential and self._credential is not None:
            close_fn = getattr(self._credential, "close", None)
            if callable(close_fn):
                close_fn()
            self._credential = None
            self._owns_credential = False

    @property
    def knowledge_search_mode(self) -> str:
        return "azure_ai_search" if self.search_endpoint else "curated_policy_corpus"

    def functions_for_template(
        self,
        template_id: str,
        agent_name: str,
        *,
        extra_functions: dict[str, Any] | None = None,
        include_knowledge: bool = True,
    ) -> dict[str, Any]:
        """Return `{tool_name: callable}` for a template, bound to this plane's search settings."""
        if template_id not in TEMPLATE_IDS and template_id != PROMPT_ONLY_ID:
            raise ValueError("Unsupported template_id")
        tools = list(create_demo_tools(template_id, agent_name))
        if include_knowledge:
            tools.extend(create_knowledge_tools(
                template_id,
                agent_name,
                search_endpoint=self.search_endpoint,
                search_index=self.search_index,
                restricted_search_index=(
                    self.restricted_search_index if can_access_restricted_knowledge(template_id) else ""
                ),
                search_credential=self._resolve_credential(),
                search_opener=self._search_opener,
            ))
        mapping = {fn.__name__: fn for fn in tools}
        if extra_functions:
            mapping.update(extra_functions)
        return mapping

    def list_tools(self, *, template_id: str | None = None) -> list[dict[str, Any]]:
        """List MCP tool descriptors, optionally scoped to one specialist template."""
        if template_id is not None:
            if template_id not in TEMPLATE_IDS and template_id != PROMPT_ONLY_ID:
                raise ValueError("Unsupported template_id")
            functions = self.functions_for_template(template_id, "mcp-tool-plane")
            return [_mcp_tool_descriptor(fn, (template_id,)) for fn in functions.values()]

        by_name: dict[str, tuple[Any, list[str]]] = {}
        for tid in sorted(TEMPLATE_IDS):
            for fn in self.functions_for_template(tid, "mcp-tool-plane").values():
                if fn.__name__ not in by_name:
                    by_name[fn.__name__] = (fn, [tid])
                else:
                    by_name[fn.__name__][1].append(tid)
        return [_mcp_tool_descriptor(fn, tuple(tids)) for fn, tids in by_name.values()]

    def _probe_single_index(self, base_url: str, index_name: str, token: str, *, timeout: float) -> None:
        safe_index = validate_search_index(index_name)
        url = f"{base_url}/indexes('{safe_index}')/docs/search?api-version={SEARCH_API_VERSION}"
        payload = json.dumps({"search": "*", "top": 0, "count": False}).encode("utf-8")
        # URL scheme and host are restricted to https://*.search.windows.net by validate_search_endpoint.
        req = urllib_request.Request(  # noqa: S310
            url,
            data=payload,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "Authorization": f"Bearer {token}",
            },
        )
        open_fn = self._search_opener or open_without_redirects
        with open_fn(req, timeout=timeout) as response:
            raw = response.read(16_384).decode("utf-8", errors="replace")
        body = json.loads(raw)
        if not isinstance(body, dict) or not isinstance(body.get("value"), list):
            raise ValueError("Azure AI Search probe returned an invalid response")

    def probe_sync(self, timings: dict[str, Any] | None = None, *, timeout: float = 5.0) -> dict[str, Any]:
        """Verify tool-descriptor registration and, when configured, Azure AI Search reachability."""
        timings = {} if timings is None else timings
        descriptors = self.list_tools()
        tool_count = len(descriptors)
        timings["tool_count"] = tool_count
        timings["knowledge_mode"] = self.knowledge_search_mode
        if tool_count == 0:
            raise RuntimeError("MCP tool registry is empty")
        if not self.search_endpoint:
            timings["search_status"] = "disabled"
            timings["restricted_search_status"] = "disabled"
            return timings

        search_started = time.monotonic()
        try:
            base_url = validate_search_endpoint(self.search_endpoint)
            token = _acquire_bearer_token(SEARCH_SCOPE, credential=self._resolve_credential())
            self._probe_single_index(base_url, self.search_index, token, timeout=timeout)
        except Exception as problem:
            timings["search_ms"] = round((time.monotonic() - search_started) * 1000)
            timings["search_status"] = "unavailable"
            timings["error_type"] = type(problem).__name__
            raise
        timings["search_ms"] = round((time.monotonic() - search_started) * 1000)
        timings["search_status"] = "ready"

        if not self.restricted_search_index or self.restricted_search_index == self.search_index:
            timings["restricted_search_status"] = "disabled"
            return timings

        restricted_started = time.monotonic()
        try:
            self._probe_single_index(base_url, self.restricted_search_index, token, timeout=timeout)
        except Exception as problem:
            timings["restricted_search_ms"] = round((time.monotonic() - restricted_started) * 1000)
            timings["restricted_search_status"] = "unavailable"
            timings["error_type"] = type(problem).__name__
            raise
        timings["restricted_search_ms"] = round((time.monotonic() - restricted_started) * 1000)
        timings["restricted_search_status"] = "ready"
        return timings

    async def check(self, timings: dict[str, Any] | None = None) -> dict[str, Any]:
        """Run the read-only MCP tool plane probe off the event loop."""
        return await asyncio.to_thread(self.probe_sync, timings)

    def call_tool(
        self,
        tool_name: str,
        arguments: dict[str, Any] | None,
        *,
        agent_name: str,
        template_id: str | None = None,
        extra_functions: dict[str, Any] | None = None,
    ) -> tuple[bool, str]:
        """Execute one registered read-only tool and return `(succeeded, json_receipt)`."""
        has_tool_name = isinstance(tool_name, str) and bool(tool_name.strip())
        valid_agent = isinstance(agent_name, str) and bool(MCP_AGENT_NAME_PATTERN.fullmatch(agent_name))
        safe_agent_name = agent_name if valid_agent else "unknown"

        functions: dict[str, Any] | None = None
        template_error = False
        if has_tool_name and valid_agent:
            if template_id is not None:
                try:
                    functions = self.functions_for_template(
                        template_id, agent_name, extra_functions=extra_functions,
                    )
                except ValueError:
                    template_error = True
            else:
                functions = {}
                for tid in sorted(TEMPLATE_IDS):
                    for fn in self.functions_for_template(tid, agent_name).values():
                        functions.setdefault(fn.__name__, fn)
                if extra_functions:
                    functions.update(extra_functions)

        registered_tool_name = (
            tool_name
            if (has_tool_name and functions is not None and tool_name in functions)
            else "invalid_tool"
        )
        with self._telemetry.trace_tool_execution(
            tool_name=registered_tool_name,
            agent_name=safe_agent_name,
        ) as trace_recorder:
            if not has_tool_name:
                trace_recorder.mark_error("tool_failed")
                return False, json.dumps({"status": "failed", "error": "Invalid tool call"})
            if not valid_agent:
                trace_recorder.mark_error("tool_failed")
                return False, json.dumps({"status": "failed", "error": "Invalid agent name"})
            if template_error or functions is None:
                trace_recorder.mark_error("tool_failed")
                return False, json.dumps({"status": "failed", "error": "Unsupported template"})

            function = functions.get(tool_name)
            if (
                function is None
                or not isinstance(arguments, dict)
                or set(arguments) != set(inspect.signature(function).parameters)
                or any(not isinstance(value, str) for value in arguments.values())
            ):
                trace_recorder.mark_error("tool_failed")
                return False, json.dumps({"status": "failed", "error": "Invalid tool call"})
            try:
                output = function(**arguments)
            except ValueError as problem:
                trace_recorder.mark_error("tool_failed")
                return False, json.dumps({"status": "failed", "error": str(problem)})
            return True, output

    def run_responses_tool_call(
        self,
        call: dict[str, Any],
        *,
        agent_name: str,
        template_id: str,
        extra_functions: dict[str, Any] | None = None,
    ) -> str:
        """Execute a Responses/Realtime `function_call` dict through this unified MCP plane."""
        try:
            arguments = json.loads(call.get("arguments") or "{}")
        except (TypeError, ValueError):
            arguments = None
        _, output = self.call_tool(
            call.get("name", ""),
            arguments,
            agent_name=agent_name,
            template_id=template_id,
            extra_functions=extra_functions,
        )
        return output

    def summary(self) -> dict[str, Any]:
        """Return safe read-only MCP tool plane capabilities for `/api/mcp/tools` and `/api/config`."""
        tools = self.list_tools()
        restricted_configured = bool(self.search_endpoint and self.restricted_search_index)
        return {
            "enabled": True,
            "endpoint": "/api/mcp",
            "protocol_version": MCP_PROTOCOL_VERSION,
            "server": {"name": MCP_SERVER_NAME, "version": MCP_SERVER_VERSION},
            "knowledge_search_mode": self.knowledge_search_mode,
            "knowledge_tiers": {
                "general": {
                    "classification": "Internal",
                    "index": self.search_index,
                    "mode": self.knowledge_search_mode,
                    "templates": sorted(GENERAL_KNOWLEDGE_TEMPLATES),
                },
                "restricted": {
                    "classification": "Restricted",
                    "index": self.restricted_search_index or DEFAULT_RESTRICTED_SEARCH_INDEX,
                    "configured": restricted_configured,
                    "mode": "azure_ai_search" if restricted_configured else "curated_policy_corpus",
                    "templates": sorted(RESTRICTED_KNOWLEDGE_TEMPLATES),
                },
            },
            "tool_count": len(tools),
            "tools": [
                {
                    "name": item["name"],
                    "description": item["description"],
                    "templates": item["_meta"]["templates"],
                    "read_only": True,
                }
                for item in tools
            ],
        }


def default_mcp_tool_plane(
    *,
    search_endpoint: str | None = None,
    search_index: str | None = None,
    restricted_search_index: str | None = None,
    bearer_token_sha256: str | None = None,
    telemetry: LabTelemetry | None = None,
) -> MCPToolPlane:
    """Build an MCPToolPlane from explicit settings or environment variables."""
    resolved_endpoint = (
        os.getenv("KNOWLEDGE_SEARCH_ENDPOINT", "").strip()
        if search_endpoint is None
        else search_endpoint.strip()
    )
    resolved_index = (
        os.getenv("KNOWLEDGE_SEARCH_INDEX", DEFAULT_SEARCH_INDEX).strip()
        if search_index is None
        else search_index.strip()
    ) or DEFAULT_SEARCH_INDEX
    resolved_restricted = (
        os.getenv("KNOWLEDGE_SEARCH_RESTRICTED_INDEX", "").strip()
        if restricted_search_index is None
        else restricted_search_index.strip()
    )
    resolved_hash = (
        os.getenv("WORKBENCH_MCP_TOKEN_SHA256", "").strip().lower()
        if bearer_token_sha256 is None
        else bearer_token_sha256.strip().lower()
    )
    return MCPToolPlane(
        search_endpoint=resolved_endpoint,
        search_index=resolved_index,
        restricted_search_index=resolved_restricted,
        bearer_token_sha256=resolved_hash,
        telemetry=telemetry,
    )


def _bearer_authorized(request: Request, expected_sha256: str) -> bool:
    if not expected_sha256:
        return False
    auth = request.headers.get("authorization", "")
    prefix, _, token = auth.partition(" ")
    if prefix.lower() != "bearer" or not token.strip():
        return False
    digest = hashlib.sha256(token.strip().encode("utf-8")).hexdigest()
    return hmac.compare_digest(digest, expected_sha256)


def mcp_router(settings, plane: MCPToolPlane) -> APIRouter:
    """Mount `GET /api/mcp/tools` and Streamable-HTTP `POST /api/mcp` on the Lab FastAPI app."""
    router = APIRouter()
    gate = RateGate(120, 16)

    @router.get("/api/mcp/tools")
    async def list_mcp_summary(template_id: str | None = None, template: str | None = None):
        selected = template_id if template_id is not None else template
        if selected is not None:
            if selected not in TEMPLATE_IDS and selected != PROMPT_ONLY_ID:
                return JSONResponse({"error": "unknown_template"}, status_code=400)
            tools = plane.list_tools(template_id=selected)
            return {
                "enabled": True,
                "endpoint": "/api/mcp",
                "protocol_version": MCP_PROTOCOL_VERSION,
                "knowledge_search_mode": plane.knowledge_search_mode,
                "template_id": selected,
                "tools": tools,
            }
        return plane.summary()

    @router.post("/api/mcp")
    async def handle_mcp_rpc(request: Request):
        if request.headers.get("sec-fetch-site") == "cross-site":
            return api_error(request, 403, "origin_rejected")
        origin = request.headers.get("origin")
        if origin is not None and origin not in settings.origins:
            return api_error(request, 403, "origin_rejected")

        if plane.bearer_token_sha256:
            if not _bearer_authorized(request, plane.bearer_token_sha256):
                return api_error(request, 403, "origin_rejected")
        elif not request_allowed(request, settings.origins):
            return api_error(request, 403, "origin_rejected")

        if not gate.try_admit():
            return api_error(request, 429, "rate_limited", retry_after=10)

        async with gate.slots:
            try:
                raw_body = await read_json_body(request, MAX_REQUEST_BYTES)
            except RequestRejected as problem:
                return api_error(request, problem.status, problem.code)
            try:
                envelope = json.loads(raw_body)
            except ValueError:
                return _jsonrpc_error(None, RPC_PARSE_ERROR, "Parse error: invalid JSON")

            if not isinstance(envelope, dict) or envelope.get("jsonrpc") != "2.0":
                return _jsonrpc_error(None, RPC_INVALID_REQUEST, "Invalid Request: expected JSON-RPC 2.0 object")

            req_id = envelope.get("id")
            method = envelope.get("method")
            params = envelope.get("params")
            if not isinstance(method, str) or method not in MCP_ALLOWED_METHODS:
                return _jsonrpc_error(req_id, RPC_METHOD_NOT_FOUND, "Method not found")
            if params is not None and not isinstance(params, dict):
                return _jsonrpc_error(req_id, RPC_INVALID_PARAMS, "Invalid params: expected object")

            if method == "notifications/initialized":
                return JSONResponse(
                    {"status": "accepted"},
                    status_code=202,
                    headers={"MCP-Protocol-Version": MCP_PROTOCOL_VERSION},
                )

            if method == "ping":
                return _jsonrpc_ok(req_id, {})

            if method == "initialize":
                return _jsonrpc_ok(req_id, {
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": MCP_SERVER_NAME, "version": MCP_SERVER_VERSION},
                })

            template_id = (
                request.query_params.get("template")
                or request.headers.get("x-mcp-template-id")
                or None
            )
            if template_id is not None and template_id not in TEMPLATE_IDS and template_id != PROMPT_ONLY_ID:
                return _jsonrpc_error(req_id, RPC_INVALID_PARAMS, "Unknown template scope")

            if method == "tools/list":
                return _jsonrpc_ok(req_id, {"tools": plane.list_tools(template_id=template_id)})

            # method == "tools/call"
            call_params = params or {}
            tool_name = call_params.get("name")
            arguments = call_params.get("arguments")
            if not isinstance(tool_name, str) or not isinstance(arguments, dict):
                return _jsonrpc_error(req_id, RPC_INVALID_PARAMS, "tools/call requires string name and object arguments")

            agent_name = (request.headers.get("x-mcp-agent-name") or "mcp-tool-plane").strip()
            if not MCP_AGENT_NAME_PATTERN.fullmatch(agent_name):
                return _jsonrpc_error(req_id, RPC_INVALID_PARAMS, "Invalid X-MCP-Agent-Name header")

            succeeded, receipt_json = await asyncio.to_thread(
                plane.call_tool,
                tool_name,
                arguments,
                agent_name=agent_name,
                template_id=template_id,
            )
            return _jsonrpc_ok(req_id, {
                "content": [{"type": "text", "text": receipt_json}],
                "isError": not succeeded,
            })

    return router
