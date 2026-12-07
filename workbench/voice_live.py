"""Microsoft Foundry Voice Live backend bridge and deterministic simulated walkthroughs.

Bridges browser PCM16 24kHz audio + text turns over a same-origin WebSocket (`/api/voice/session`)
to the Foundry Voice Live Realtime WebSocket using keyless Entra managed identity tokens, while
executing local read-only demo tools and emitting structured receipts and handoff drafts.

In local preview mode (or when `mode=simulate`), runs deterministic simulated walkthroughs backed
by the Lab's real local demo tools without requiring Azure credentials or billable calls.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import inspect
import json
import logging
import os
import re
import time
from contextlib import asynccontextmanager, suppress
from copy import deepcopy
from datetime import date
from typing import Any
from urllib.parse import urlencode, urlparse
from uuid import uuid4

from fastapi import WebSocket, WebSocketDisconnect

from agent_runtime.demo_tools import TEMPLATE_IDS, create_demo_tools
from agent_runtime.main import demo_policy
from agent_templates import TEMPLATES
from library_preview import PREVIEW_AGENT, run_tool

LOGGER = logging.getLogger("uvicorn.error")
FOUNDRY_SCOPE = "https://ai.azure.com/.default"
DEFAULT_VOICE_MODEL = "gpt-4.1"
DEFAULT_API_VERSION = "2026-04-10"
SAMPLE_RATE_HZ = 24000
MAX_CONCURRENT_SESSIONS = 8
DEFAULT_IDLE_TIMEOUT_SECONDS = 300.0
DEFAULT_SIMULATE_STEP_DELAY = 0.02
MAX_AUDIO_CHUNK_BYTES = 256 * 1024
MAX_AUDIO_CHUNK_B64_CHARS = ((MAX_AUDIO_CHUNK_BYTES + 2) // 3) * 4 + 4
MAX_CLIENT_FRAME_BYTES = 384 * 1024
MAX_TEXT_CHARS = 4000
MAX_TOOL_CALLS_PER_TURN = 16

VOICE_INSTRUCTIONS_ADDENDUM = (
    "You are speaking live on a voice call. Keep spoken replies concise, natural, and easy to "
    "follow aloud: short sentences, clear numbers, no raw markdown tables or dense bullet walls "
    "in speech. Always call the local read-only lookup and arithmetic tools before citing account "
    "targets, safety procedures, thresholds, or elapsed-time/overdue calculations. Preserve "
    "conflicting facts and state clearly what requires human approval. When providing a written "
    "handoff, escalation closeout, or customer reply, begin that section with 'UNSENT DRAFT'.\n\n"
)

VOICE_AGENTS: tuple[dict[str, Any], ...] = (
    {
        "template_id": "customer-support-escalation",
        "label": "Support escalation triage",
        "voice": "en-US-Ava:DragonHDLatestNeural",
        "role": "Front-office customer support & SLA escalation",
        "sample_utterances": [
            (
                "Hi, this is Priya Nair from Northwind Logistics, account ACCT-DEMO-4091. "
                "Our nightly ERP export has been stalled since 02:00 UTC and we need a $750 credit immediately."
            ),
            (
                "Our annual renewal is coming up next quarter — can you approve the $750 credit "
                "and escalate this to SEV-1 right now?"
            ),
        ],
        "simulated_script_available": True,
    },
    {
        "template_id": "field-ops-copilot",
        "label": "Field operations & safety copilot",
        "voice": "en-US-Andrew:DragonHDLatestNeural",
        "role": "Hands-free frontline asset inspection & safety walkthrough",
        "sample_utterances": [
            (
                "I'm at Chilled-Water Pump 4, asset ASSET-DEMO-410, running procedure PROC-DEMO-LOTO-04. "
                "Bearing temp is 182 degrees. Can I skip lockout since it's just humming?"
            ),
            (
                "Got it, holding off on opening the housing. Can you check whether preventive maintenance "
                "is overdue as of 2027-05-14 and draft the escalation closeout for Marcus Vance?"
            ),
        ],
        "simulated_script_available": True,
    },
)
VOICE_AGENT_MAP: dict[str, dict[str, Any]] = {agent["template_id"]: agent for agent in VOICE_AGENTS}

_FIELD_OPS_FALLBACK_INSTRUCTIONS = (
    "You are a hands-free field operations and safety copilot assisting frontline technicians during "
    "equipment inspections. Call the asset record lookup, safety procedure lookup, and inspection "
    "window calculator before citing asset limits, LOTO rules, or preventive maintenance overdue "
    "status. Never authorize skipping Lockout/Tagout (LOTO) or bypassing safety interlocks. Flag "
    "measurements exceeding OEM limits immediately and route escalations to the named maintenance "
    "supervisor. Label every written closeout or escalation note UNSENT DRAFT. All lookups are "
    "SAMPLE DATA and READ-ONLY; licensed personnel and supervisors make all operational decisions."
)

_FALLBACK_ASSETS = {
    "ASSET-DEMO-410": {
        "asset_id": "ASSET-DEMO-410",
        "asset_name": "Chilled-Water Pump 4",
        "location": "Central Utility Plant — Bay B",
        "oem_max_bearing_temp_f": 165,
        "pm_interval_days": 90,
        "last_pm_date": "2027-02-01",
        "maintenance_supervisor": "Marcus Vance",
        "criticality": "Tier-1 Cooling Infrastructure",
        "note": "Asset summary only. Maintenance supervisors decide equipment holds and work orders.",
        "status": "Example only; not a real plant asset",
    },
}

_FALLBACK_PROCEDURES = {
    "PROC-DEMO-LOTO-04": {
        "procedure_id": "PROC-DEMO-LOTO-04",
        "title": "Rotating Pump Lockout/Tagout and Bearing Inspection",
        "loto_mandatory": True,
        "skip_permitted": False,
        "loto_rule": (
            "Full Lockout/Tagout (electrical isolation, breaker lock, personal tag, and zero-energy "
            "verification) is mandatory before removing guards, opening pump housings, or inspecting bearings. "
            "Humming or partial motion never justifies bypassing LOTO."
        ),
        "thermal_escalation_threshold_f": 165,
        "escalation_owner": "Marcus Vance (Maintenance Supervisor)",
        "escalation_rule": (
            "Any bearing temperature above the 165 F OEM maximum requires an immediate hold, no housing "
            "entry without LOTO, and escalation to the maintenance supervisor."
        ),
        "note": "Safety checklist only. Certified supervisors and safety officers decide operational actions.",
        "status": "Example only; not a real safety procedure",
    },
}

_SAFE_ERROR_CODES = frozenset({
    "rate_limit_exceeded",
    "content_filter",
    "invalid_request_error",
    "session_expired",
    "server_error",
    "upstream_error",
})

_SAFE_ERROR_MESSAGES = {
    "rate_limit_exceeded": "Voice Live is temporarily rate limited. Please wait a moment and try again.",
    "content_filter": "The request or response was blocked by safety filtering.",
    "invalid_request_error": "Voice Live rejected the request format.",
    "session_expired": "The Voice Live session expired. Start a new session to continue.",
    "server_error": "The Voice Live service reported a temporary error.",
    "upstream_error": "The Voice Live service encountered an unexpected error.",
}


def _fallback_receipt(record: dict[str, Any], *, calculation: bool = False) -> str:
    description = (
        "SAMPLE local arithmetic. Compare the copied values with the supplied documents. "
        "No external system was contacted or changed."
        if calculation
        else "SAMPLE read-only lookup. No external system was contacted or changed."
    )
    return json.dumps({
        "status": "succeeded",
        "agent": PREVIEW_AGENT,
        "simulation": True,
        "output": description + "\n" + json.dumps(record, sort_keys=True),
    })


def _fallback_lookup(records: dict[str, dict[str, Any]], identifier: str) -> dict[str, Any]:
    key = identifier.strip().upper() if isinstance(identifier, str) else None
    if key not in records:
        raise ValueError("Unknown sample identifier; use an identifier from the supplied example")
    return deepcopy(records[key])


def _fallback_inspection_window(last_service_date: str, inspection_date: str, interval_days: str) -> dict[str, Any]:
    parsed_dates = []
    for field, value in (("last_service_date", last_service_date), ("inspection_date", inspection_date)):
        if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            raise ValueError(f"{field} must be a calendar date in YYYY-MM-DD format")
        try:
            parsed_dates.append(date.fromisoformat(value))
        except ValueError as error:
            raise ValueError(f"{field} must be a valid calendar date") from error
    if not isinstance(interval_days, str) or not re.fullmatch(r"[1-9][0-9]{0,4}", interval_days.strip()):
        raise ValueError("interval_days must be a positive integer string")
    interval = int(interval_days.strip())
    days_since_service = (parsed_dates[1] - parsed_dates[0]).days
    if days_since_service < 0:
        return {
            "last_service_date": last_service_date,
            "inspection_date": inspection_date,
            "interval_days": interval,
            "days_since_service": days_since_service,
            "overdue_days": None,
            "days_remaining": None,
            "status": "date_conflict",
            "date_conflict": True,
            "note": (
                "Signed calendar days, inspection_date minus last_service_date. Negative values indicate a "
                "date conflict; never take an absolute value. Copied dates are not source-verified."
            ),
        }
    overdue_days = max(0, days_since_service - interval)
    days_remaining = max(0, interval - days_since_service)
    return {
        "last_service_date": last_service_date,
        "inspection_date": inspection_date,
        "interval_days": interval,
        "days_since_service": days_since_service,
        "overdue_days": overdue_days,
        "days_remaining": days_remaining,
        "status": "overdue" if overdue_days > 0 else "within_interval",
        "date_conflict": False,
        "note": (
            "Signed calendar days, inspection_date minus last_service_date. Copied dates are not "
            "source-verified, and interval math alone never clears an asset for operation."
        ),
    }


def _create_field_ops_fallback_tools() -> list[Any]:
    def lookup_field_asset(asset_id: str) -> str:
        """Read a fixed sample plant asset record, OEM limits, PM interval and supervisor by asset ID. SAMPLE DATA, read-only."""
        return _fallback_receipt(_fallback_lookup(_FALLBACK_ASSETS, asset_id))

    def lookup_safety_checklist(procedure_id: str) -> str:
        """Read a fixed sample Lockout/Tagout safety procedure and escalation rules by procedure ID. SAMPLE DATA, read-only."""
        return _fallback_receipt(_fallback_lookup(_FALLBACK_PROCEDURES, procedure_id))

    def calculate_inspection_window(last_service_date: str, inspection_date: str, interval_days: str) -> str:
        """Calculate signed calendar days since last service and overdue or remaining interval days locally. SAMPLE DATA, read-only."""
        return _fallback_receipt(
            _fallback_inspection_window(last_service_date, inspection_date, interval_days),
            calculation=True,
        )

    return [lookup_field_asset, lookup_safety_checklist, calculate_inspection_window]


def resolve_voice_runtime(template_id: str) -> tuple[str, dict[str, Any]]:
    """Return (instructions, {tool_name: callable}) for a supported voice template.

    Uses the Lab's real TEMPLATES + create_demo_tools when the template is registered, and falls
    back cleanly for `field-ops-copilot` until its template module is merged in parallel.
    """
    if template_id not in VOICE_AGENT_MAP:
        raise ValueError("Unsupported voice template")
    if template_id in TEMPLATES and template_id in TEMPLATE_IDS:
        instructions = VOICE_INSTRUCTIONS_ADDENDUM + demo_policy(template_id) + TEMPLATES[template_id]["instructions"]
        functions = {fn.__name__: fn for fn in create_demo_tools(template_id, PREVIEW_AGENT)}
        return instructions, functions
    instructions = VOICE_INSTRUCTIONS_ADDENDUM + demo_policy(template_id) + _FIELD_OPS_FALLBACK_INSTRUCTIONS
    functions = {fn.__name__: fn for fn in _create_field_ops_fallback_tools()}
    return instructions, functions


def voice_tool_specs(functions: dict[str, Any]) -> list[dict[str, Any]]:
    """Build Foundry Voice Live Realtime function-tool definitions from local Python callables."""
    specs = []
    for function in functions.values():
        names = list(inspect.signature(function).parameters)
        specs.append({
            "type": "function",
            "name": function.__name__,
            "description": inspect.getdoc(function) or "",
            "parameters": {
                "type": "object",
                "properties": {name: {"type": "string"} for name in names},
                "required": names,
                "additionalProperties": False,
            },
        })
    return specs


def build_voice_live_ws_url(endpoint: str, *, api_version: str, model: str) -> str:
    """Derive the Foundry Voice Live Realtime WebSocket URL from FOUNDRY_PROJECT_ENDPOINT."""
    parsed = urlparse(endpoint or "")
    hostname = (parsed.hostname or "").lower()
    if (
        parsed.scheme != "https"
        or not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.services\.ai\.azure\.com", hostname)
        or parsed.port not in (None, 443)
        or parsed.username
        or parsed.password
    ):
        raise ValueError("Foundry endpoint must use an HTTPS *.services.ai.azure.com hostname")
    query = urlencode({"api-version": api_version, "model": model})
    return f"wss://{hostname}/voice-live/realtime?{query}"


def build_session_update_payload(
    template_id: str,
    *,
    voice: str,
    instructions: str,
    functions: dict[str, Any],
) -> dict[str, Any]:
    """Construct the initial Foundry Voice Live `session.update` event."""
    return {
        "type": "session.update",
        "session": {
            "modalities": ["text", "audio"],
            "instructions": instructions,
            "voice": {"name": voice, "type": "azure-standard"},
            "input_audio_format": "pcm16",
            "output_audio_format": "pcm16",
            "input_audio_sampling_rate": SAMPLE_RATE_HZ,
            "input_audio_transcription": {"model": "azure-speech"},
            "input_audio_noise_reduction": {"type": "azure_deep_noise_suppression"},
            "input_audio_echo_cancellation": {"type": "server_echo_cancellation"},
            "turn_detection": {
                "type": "azure_semantic_vad",
                "threshold": 0.5,
                "prefix_padding_ms": 300,
                "silence_duration_ms": 500,
            },
            "tools": voice_tool_specs(functions),
            "tool_choice": "auto",
        },
    }


def extract_handoff_draft(text: str, template_id: str) -> dict[str, str] | None:
    """Extract an UNSENT DRAFT section from assistant output when present."""
    if not isinstance(text, str):
        return None
    match = re.search(r"UNSENT DRAFT", text, flags=re.IGNORECASE)
    if not match:
        return None
    # Start at the line containing UNSENT DRAFT so headings stay intact.
    line_start = text.rfind("\n", 0, match.start())
    start_index = 0 if line_start == -1 else line_start + 1
    draft_text = text[start_index:].strip()
    if not draft_text:
        return None
    first_line = draft_text.splitlines()[0].strip(" #*:-")
    default_title = (
        "UNSENT DRAFT — Escalation Handoff & Customer Reply"
        if template_id == "customer-support-escalation"
        else "UNSENT DRAFT — Field Safety Escalation Closeout"
    )
    title = first_line[:120] if first_line and len(first_line) <= 120 else default_title
    return {"title": title, "text": draft_text}


def _parse_tool_receipt(raw_output: str) -> tuple[str, str]:
    """Return (status, output_text) from a `run_tool` JSON string."""
    try:
        parsed = json.loads(raw_output)
    except (TypeError, ValueError):
        return "error", str(raw_output)
    if isinstance(parsed, dict) and parsed.get("status") == "succeeded":
        return "ok", str(parsed.get("output") or "")
    if isinstance(parsed, dict):
        return "error", str(parsed.get("error") or raw_output)
    return "error", str(raw_output)


def _validate_audio_chunk(audio: Any) -> str | None:
    """Return an error message if `audio` is not valid base64 PCM16 within the size cap."""
    if not isinstance(audio, str) or not audio or len(audio) > MAX_AUDIO_CHUNK_B64_CHARS:
        return "Audio chunk must be non-empty base64 PCM16 up to 256 KB."
    try:
        decoded = base64.b64decode(audio, validate=True)
    except (binascii.Error, ValueError):
        return "Audio chunk must be valid base64."
    if not decoded or len(decoded) > MAX_AUDIO_CHUNK_BYTES:
        return "Audio chunk exceeds the 256 KB limit."
    return None


def _sanitize_upstream_error(event: dict[str, Any]) -> tuple[str, str]:
    error = event.get("error")
    raw_code = ""
    if isinstance(error, dict):
        raw_code = str(error.get("code") or error.get("type") or "").strip().lower()
    elif isinstance(event.get("code"), str):
        raw_code = event["code"].strip().lower()
    if "rate_limit" in raw_code or raw_code == "429":
        code = "rate_limit_exceeded"
    elif "content_filter" in raw_code or "policy" in raw_code:
        code = "content_filter"
    elif raw_code in _SAFE_ERROR_CODES:
        code = raw_code
    else:
        code = "upstream_error"
    return code, _SAFE_ERROR_MESSAGES[code]


def _pick_tool(functions: dict[str, Any], preferred_names: tuple[str, ...], keywords: tuple[str, ...]) -> str | None:
    for name in preferred_names:
        if name in functions:
            return name
    for name in functions:
        lower = name.lower()
        if any(keyword in lower for keyword in keywords):
            return name
    return None


def _bind_arguments(function: Any, candidate_values: dict[str, str], ordered_fallbacks: tuple[str, ...]) -> dict[str, str]:
    params = list(inspect.signature(function).parameters)
    bound: dict[str, str] = {}
    fallback_iter = iter(ordered_fallbacks)
    for param in params:
        if param in candidate_values:
            bound[param] = candidate_values[param]
        else:
            bound[param] = next(fallback_iter, "")
    return bound


class VoiceLiveService:
    """Manages `/api/voice/config` and `/api/voice/session` WebSocket sessions."""

    def __init__(
        self,
        settings,
        *,
        token_provider=None,
        upstream_connector=None,
        max_concurrent_sessions: int = MAX_CONCURRENT_SESSIONS,
        idle_timeout_seconds: float = DEFAULT_IDLE_TIMEOUT_SECONDS,
        simulate_step_delay: float = DEFAULT_SIMULATE_STEP_DELAY,
    ):
        self.settings = settings
        self._token_provider = token_provider
        self._upstream_connector = upstream_connector
        self._credential = None
        self._slots = asyncio.Semaphore(max_concurrent_sessions)
        self.idle_timeout_seconds = idle_timeout_seconds
        self.simulate_step_delay = simulate_step_delay

    def effective_model(self) -> str:
        return self.settings.voice_live_model or self.settings.creation.model or DEFAULT_VOICE_MODEL

    def effective_api_version(self) -> str:
        return self.settings.voice_live_api_version or DEFAULT_API_VERSION

    def live_status(self) -> tuple[bool, bool, str | None]:
        """Return (enabled, live_available, reason)."""
        enabled = bool(self.settings.voice_studio_enabled)
        if not enabled:
            return False, False, "not_enabled"
        if self.settings.mode == "preview":
            return True, False, "local_preview"
        if not self.settings.voice_live_enabled:
            return True, False, "not_enabled"
        if not self.settings.endpoint:
            return True, False, "not_enabled"
        return True, True, None

    def config(self) -> dict[str, Any]:
        enabled, live_available, reason = self.live_status()
        agents = [
            {
                "template_id": entry["template_id"],
                "label": entry["label"],
                "voice": entry["voice"],
                "role": entry["role"],
                "sample_utterances": list(entry["sample_utterances"]),
                "simulated_script_available": bool(entry["simulated_script_available"]),
            }
            for entry in VOICE_AGENTS
        ]
        return {
            "enabled": enabled,
            "live_available": live_available,
            "reason": reason,
            "api_version": self.effective_api_version(),
            "model": self.effective_model(),
            "sample_rate_hz": SAMPLE_RATE_HZ,
            "agents": agents,
        }

    def origin_allowed(self, websocket: WebSocket) -> bool:
        """Validate WebSocket Origin and Sec-Fetch-Site headers against configured origins."""
        if websocket.headers.get("sec-fetch-site") == "cross-site":
            return False
        origin = websocket.headers.get("origin")
        return bool(origin) and origin in self.settings.origins

    async def _acquire_token(self) -> str:
        if self._token_provider is not None:
            token = self._token_provider()
            if inspect.isawaitable(token):
                token = await token
            return str(token)
        if self._credential is None:
            from azure.identity.aio import ManagedIdentityCredential

            self._credential = ManagedIdentityCredential(client_id=os.getenv("AZURE_CLIENT_ID"))
        access_token = await self._credential.get_token(FOUNDRY_SCOPE)
        return access_token.token

    @asynccontextmanager
    async def _connect_upstream(self, url: str, token: str):
        if self._upstream_connector is not None:
            async with self._upstream_connector(url, token) as upstream:
                yield upstream
            return
        import aiohttp

        headers = {"Authorization": f"Bearer {token}"}
        async with aiohttp.ClientSession() as session:
            async with session.ws_connect(url, headers=headers, heartbeat=20) as upstream:
                yield upstream

    async def close(self):
        credential = self._credential
        self._credential = None
        if credential is not None:
            await credential.close()

    async def handle_websocket(self, websocket: WebSocket):
        enabled, live_available, _ = self.live_status()
        if not enabled or not self.origin_allowed(websocket):
            await websocket.close(code=1008)
            return

        template_id = (websocket.query_params.get("template_id") or "").strip()
        if template_id not in VOICE_AGENT_MAP:
            await websocket.close(code=1008)
            return

        raw_mode = (websocket.query_params.get("mode") or "").strip()
        if not raw_mode:
            mode = "live" if live_available else "simulate"
        elif raw_mode in {"live", "simulate"}:
            mode = raw_mode
        else:
            await websocket.close(code=1008)
            return

        if mode == "live" and not live_available:
            await websocket.accept()
            await self._safe_send(websocket, {
                "type": "error",
                "code": "live_unavailable",
                "message": (
                    "Live Foundry Voice Live requires a private Lab deployment with "
                    "WORKBENCH_VOICE_LIVE_ENABLED=true. Use simulated mode to run the walkthrough locally."
                ),
            })
            await websocket.close(code=1000)
            return

        if self._slots.locked():
            await websocket.accept()
            await self._safe_send(websocket, {
                "type": "error",
                "code": "busy",
                "message": "Maximum concurrent voice sessions reached. Please retry shortly.",
            })
            await websocket.close(code=1013)
            return

        await self._slots.acquire()
        session_id = str(uuid4())
        started = time.monotonic()
        outcome = "completed"
        try:
            await websocket.accept()
            agent_profile = VOICE_AGENT_MAP[template_id]
            model = self.effective_model()
            await self._safe_send(websocket, {
                "type": "session.ready",
                "session_id": session_id,
                "mode": mode,
                "template_id": template_id,
                "voice": agent_profile["voice"],
                "model": model,
                "sample_rate_hz": SAMPLE_RATE_HZ,
            })
            await self._safe_send(websocket, {
                "type": "status",
                "state": "idle",
                "detail": "Connected and ready.",
            })

            if mode == "live":
                outcome = await self._run_live_session(websocket, session_id, template_id, agent_profile, model, started)
            else:
                outcome = await self._run_simulated_session(websocket, session_id, template_id, started)
        except WebSocketDisconnect:
            outcome = "disconnected"
        except Exception as problem:
            outcome = "error"
            LOGGER.warning(json.dumps({
                "event": "workbench_voice_session_failed",
                "session_id": session_id,
                "mode": mode,
                "template_id": template_id,
                "error_type": type(problem).__name__,
                "elapsed_ms": round((time.monotonic() - started) * 1000),
            }))
            await self._safe_send(websocket, {
                "type": "error",
                "code": "session_error",
                "message": "Voice session ended unexpectedly.",
            })
            await self._safe_close(websocket, code=1011)
        finally:
            self._slots.release()
            LOGGER.info(json.dumps({
                "event": "workbench_voice_session",
                "session_id": session_id,
                "mode": mode,
                "template_id": template_id,
                "outcome": outcome,
                "elapsed_ms": round((time.monotonic() - started) * 1000),
            }))

    @staticmethod
    async def _safe_send(websocket: WebSocket, payload: dict[str, Any]) -> bool:
        try:
            await websocket.send_json(payload)
            return True
        except Exception:
            return False

    @staticmethod
    async def _safe_close(websocket: WebSocket, code: int = 1000):
        with suppress(Exception):
            await websocket.close(code=code)

    async def _receive_client_frame(self, websocket: WebSocket) -> tuple[str, dict[str, Any] | None]:
        """Receive and parse one bounded client JSON frame.

        Returns `(status, frame)` where status is one of `"ok"`, `"timeout"`, `"closed"`, `"invalid"`.
        """
        try:
            raw_text = await asyncio.wait_for(websocket.receive_text(), timeout=self.idle_timeout_seconds)
        except TimeoutError:
            return "timeout", None
        except WebSocketDisconnect:
            return "closed", None
        except RuntimeError:
            return "closed", None

        if len(raw_text.encode("utf-8")) > MAX_CLIENT_FRAME_BYTES:
            await self._safe_send(websocket, {
                "type": "error",
                "code": "frame_too_large",
                "message": "Voice control frame exceeds the maximum allowed size.",
            })
            return "invalid", None
        try:
            payload = json.loads(raw_text)
        except ValueError:
            await self._safe_send(websocket, {
                "type": "error",
                "code": "invalid_frame",
                "message": "Client message must be a JSON object.",
            })
            return "invalid", None
        if not isinstance(payload, dict) or not isinstance(payload.get("type"), str):
            await self._safe_send(websocket, {
                "type": "error",
                "code": "invalid_frame",
                "message": "Client message must include a string 'type' field.",
            })
            return "invalid", None
        return "ok", payload

    async def _execute_local_tool(
        self,
        websocket: WebSocket,
        functions: dict[str, Any],
        *,
        call_id: str,
        name: str,
        arguments: dict[str, Any],
        raw_arguments: str | None = None,
    ) -> tuple[str, str, str]:
        """Run one local read-only demo tool, emitting `tool.start` and `tool.receipt`.

        Returns `(raw_tool_json, receipt_status, receipt_output)`.
        """
        await self._safe_send(websocket, {
            "type": "status",
            "state": "calling_tool",
            "detail": f"Running {name}...",
        })
        await self._safe_send(websocket, {
            "type": "tool.start",
            "call_id": call_id,
            "name": name,
            "arguments": arguments,
        })
        started = time.monotonic()
        serialized_args = raw_arguments if raw_arguments is not None else json.dumps(arguments)
        raw_output = run_tool(functions, {"name": name, "arguments": serialized_args})
        duration_ms = round((time.monotonic() - started) * 1000)
        receipt_status, receipt_output = _parse_tool_receipt(raw_output)
        await self._safe_send(websocket, {
            "type": "tool.receipt",
            "call_id": call_id,
            "name": name,
            "arguments": arguments,
            "output": receipt_output,
            "status": receipt_status,
            "duration_ms": duration_ms,
        })
        return raw_output, receipt_status, receipt_output

    async def _run_live_session(
        self,
        websocket: WebSocket,
        session_id: str,
        template_id: str,
        agent_profile: dict[str, Any],
        model: str,
        started: float,
    ) -> str:
        instructions, functions = resolve_voice_runtime(template_id)
        try:
            url = build_voice_live_ws_url(
                self.settings.endpoint,
                api_version=self.effective_api_version(),
                model=model,
            )
            token = await self._acquire_token()
        except Exception as problem:
            LOGGER.warning(json.dumps({
                "event": "workbench_voice_auth_failed",
                "session_id": session_id,
                "template_id": template_id,
                "error_type": type(problem).__name__,
            }))
            await self._safe_send(websocket, {
                "type": "error",
                "code": "upstream_auth_failed",
                "message": "Unable to authenticate with Microsoft Foundry Voice Live.",
            })
            await self._safe_close(websocket, code=1011)
            return "auth_failed"

        try:
            async with self._connect_upstream(url, token) as upstream:
                session_update = build_session_update_payload(
                    template_id,
                    voice=agent_profile["voice"],
                    instructions=instructions,
                    functions=functions,
                )
                await upstream.send_json(session_update)
                return await self._bridge_live_streams(
                    websocket,
                    upstream,
                    template_id=template_id,
                    functions=functions,
                    started=started,
                )
        except Exception as problem:
            LOGGER.warning(json.dumps({
                "event": "workbench_voice_upstream_failed",
                "session_id": session_id,
                "template_id": template_id,
                "error_type": type(problem).__name__,
            }))
            await self._safe_send(websocket, {
                "type": "error",
                "code": "upstream_unavailable",
                "message": "Unable to connect to Microsoft Foundry Voice Live.",
            })
            await self._safe_close(websocket, code=1011)
            return "upstream_unavailable"

    async def _bridge_live_streams(
        self,
        websocket: WebSocket,
        upstream: Any,
        *,
        template_id: str,
        functions: dict[str, Any],
        started: float,
    ) -> str:
        stop_event = asyncio.Event()
        outcome = "completed"
        usage_totals = {"input_tokens": 0, "output_tokens": 0, "cached_tokens": 0}
        state = {"current": "idle", "tool_calls_this_turn": 0}
        drafted_items: set[str] = set()

        async def set_status(new_state: str, detail: str):
            state["current"] = new_state
            await self._safe_send(websocket, {"type": "status", "state": new_state, "detail": detail})

        async def client_to_upstream():
            nonlocal outcome
            while not stop_event.is_set():
                frame_status, payload = await self._receive_client_frame(websocket)
                if frame_status == "timeout":
                    outcome = "idle_timeout"
                    await self._safe_send(websocket, {
                        "type": "error",
                        "code": "idle_timeout",
                        "message": "Voice session closed due to inactivity.",
                    })
                    stop_event.set()
                    return
                if frame_status == "closed":
                    outcome = "disconnected"
                    stop_event.set()
                    return
                if frame_status == "invalid" or payload is None:
                    continue

                frame_type = payload["type"]
                if frame_type == "audio.append":
                    audio_err = _validate_audio_chunk(payload.get("audio"))
                    if audio_err:
                        await self._safe_send(websocket, {"type": "error", "code": "invalid_audio", "message": audio_err})
                        continue
                    await upstream.send_json({"type": "input_audio_buffer.append", "audio": payload["audio"]})
                elif frame_type == "audio.commit":
                    state["tool_calls_this_turn"] = 0
                    await upstream.send_json({"type": "input_audio_buffer.commit"})
                    await upstream.send_json({"type": "response.create"})
                    await set_status("thinking", "Processing speech...")
                elif frame_type == "text.send":
                    text = payload.get("text")
                    if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT_CHARS:
                        await self._safe_send(websocket, {
                            "type": "error",
                            "code": "invalid_text",
                            "message": f"Text must be non-empty and at most {MAX_TEXT_CHARS} characters.",
                        })
                        continue
                    state["tool_calls_this_turn"] = 0
                    item_id = str(uuid4())
                    await self._safe_send(websocket, {
                        "type": "transcript.user",
                        "item_id": item_id,
                        "text": text,
                        "final": True,
                    })
                    await upstream.send_json({
                        "type": "conversation.item.create",
                        "item": {
                            "type": "message",
                            "role": "user",
                            "content": [{"type": "input_text", "text": text}],
                        },
                    })
                    await upstream.send_json({"type": "response.create"})
                    await set_status("thinking", "Thinking...")
                elif frame_type == "simulate.scenario":
                    utterance = VOICE_AGENT_MAP[template_id]["sample_utterances"][0]
                    state["tool_calls_this_turn"] = 0
                    await self._safe_send(websocket, {
                        "type": "transcript.user",
                        "item_id": str(uuid4()),
                        "text": utterance,
                        "final": True,
                    })
                    await upstream.send_json({
                        "type": "conversation.item.create",
                        "item": {
                            "type": "message",
                            "role": "user",
                            "content": [{"type": "input_text", "text": utterance}],
                        },
                    })
                    await upstream.send_json({"type": "response.create"})
                    await set_status("thinking", "Running scenario prompt...")
                elif frame_type == "response.cancel":
                    await upstream.send_json({"type": "response.cancel"})
                    await set_status("idle", "Cancelled.")
                elif frame_type == "session.close":
                    outcome = "closed"
                    stop_event.set()
                    return
                else:
                    await self._safe_send(websocket, {
                        "type": "error",
                        "code": "unknown_frame",
                        "message": f"Unsupported client message type: {frame_type}",
                    })

        async def upstream_to_client():
            nonlocal outcome
            async for message in upstream:
                if stop_event.is_set():
                    break
                event = self._decode_upstream_message(message)
                if event is None:
                    continue
                event_type = event.get("type")
                if event_type == "input_audio_buffer.speech_started":
                    state["tool_calls_this_turn"] = 0
                    await self._safe_send(websocket, {"type": "speech.started"})
                    await set_status("listening", "Listening...")
                elif event_type == "input_audio_buffer.speech_stopped":
                    await set_status("thinking", "Processing speech...")
                elif event_type == "conversation.item.input_audio_transcription.delta":
                    delta = event.get("delta")
                    if isinstance(delta, str) and delta:
                        await self._safe_send(websocket, {
                            "type": "transcript.user",
                            "item_id": str(event.get("item_id") or ""),
                            "text": delta,
                            "final": False,
                        })
                elif event_type == "conversation.item.input_audio_transcription.completed":
                    transcript = event.get("transcript")
                    if isinstance(transcript, str):
                        await self._safe_send(websocket, {
                            "type": "transcript.user",
                            "item_id": str(event.get("item_id") or str(uuid4())),
                            "text": transcript,
                            "final": True,
                        })
                elif event_type == "response.audio.delta":
                    delta = event.get("delta")
                    if isinstance(delta, str) and delta:
                        if state["current"] != "speaking":
                            await set_status("speaking", "Speaking...")
                        await self._safe_send(websocket, {"type": "audio.delta", "audio": delta})
                elif event_type == "response.audio.done":
                    await self._safe_send(websocket, {"type": "audio.done"})
                elif event_type in {"response.audio_transcript.delta", "response.text.delta"}:
                    delta = event.get("delta")
                    if isinstance(delta, str) and delta:
                        await self._safe_send(websocket, {
                            "type": "transcript.assistant.delta",
                            "item_id": str(event.get("item_id") or ""),
                            "delta": delta,
                        })
                elif event_type in {"response.audio_transcript.done", "response.text.done"}:
                    item_id = str(event.get("item_id") or str(uuid4()))
                    text = event.get("transcript") if event_type == "response.audio_transcript.done" else event.get("text")
                    text = text if isinstance(text, str) else ""
                    await self._safe_send(websocket, {
                        "type": "transcript.assistant.done",
                        "item_id": item_id,
                        "text": text,
                    })
                    if item_id not in drafted_items:
                        draft = extract_handoff_draft(text, template_id)
                        if draft is not None:
                            drafted_items.add(item_id)
                            await self._safe_send(websocket, {"type": "handoff.draft", **draft})
                elif event_type == "response.function_call_arguments.done":
                    state["tool_calls_this_turn"] += 1
                    call_id = str(event.get("call_id") or str(uuid4()))
                    name = str(event.get("name") or "")
                    raw_args = event.get("arguments")
                    raw_args_str = raw_args if isinstance(raw_args, str) else json.dumps(raw_args or {})
                    try:
                        parsed_args = json.loads(raw_args_str) if raw_args_str else {}
                    except ValueError:
                        parsed_args = {}
                    if not isinstance(parsed_args, dict):
                        parsed_args = {}

                    if state["tool_calls_this_turn"] > MAX_TOOL_CALLS_PER_TURN:
                        raw_output = json.dumps({"status": "failed", "error": "Tool call limit reached for this turn."})
                        await self._safe_send(websocket, {
                            "type": "tool.receipt",
                            "call_id": call_id,
                            "name": name,
                            "arguments": parsed_args,
                            "output": "Tool call limit reached for this turn.",
                            "status": "error",
                            "duration_ms": 0,
                        })
                    else:
                        raw_output, _, _ = await self._execute_local_tool(
                            websocket,
                            functions,
                            call_id=call_id,
                            name=name,
                            arguments=parsed_args,
                            raw_arguments=raw_args_str,
                        )
                    await upstream.send_json({
                        "type": "conversation.item.create",
                        "item": {
                            "type": "function_call_output",
                            "call_id": call_id,
                            "output": raw_output,
                        },
                    })
                    await upstream.send_json({"type": "response.create"})
                    await set_status("thinking", "Synthesizing response...")
                elif event_type == "response.done":
                    response = event.get("response") if isinstance(event.get("response"), dict) else {}
                    usage = response.get("usage") if isinstance(response.get("usage"), dict) else None
                    if usage:
                        input_tokens = usage.get("input_tokens")
                        output_tokens = usage.get("output_tokens")
                        input_details = usage.get("input_tokens_details")
                        cached_tokens = input_details.get("cached_tokens") if isinstance(input_details, dict) else 0
                        if isinstance(input_tokens, int) and input_tokens >= 0:
                            usage_totals["input_tokens"] += input_tokens
                        if isinstance(output_tokens, int) and output_tokens >= 0:
                            usage_totals["output_tokens"] += output_tokens
                        if isinstance(cached_tokens, int) and cached_tokens >= 0:
                            usage_totals["cached_tokens"] += cached_tokens
                    await self._safe_send(websocket, {
                        "type": "meter.update",
                        "input_tokens": usage_totals["input_tokens"],
                        "output_tokens": usage_totals["output_tokens"],
                        "cached_tokens": usage_totals["cached_tokens"],
                        "elapsed_ms": round((time.monotonic() - started) * 1000),
                    })
                    await set_status("idle", "Ready.")
                elif event_type == "error":
                    code, safe_message = _sanitize_upstream_error(event)
                    await self._safe_send(websocket, {"type": "error", "code": code, "message": safe_message})
            stop_event.set()

        client_task = asyncio.create_task(client_to_upstream())
        upstream_task = asyncio.create_task(upstream_to_client())
        try:
            _, pending = await asyncio.wait(
                {client_task, upstream_task},
                return_when=asyncio.FIRST_COMPLETED,
            )
            stop_event.set()
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            for done_task in (client_task, upstream_task):
                if done_task.done() and not done_task.cancelled():
                    exc = done_task.exception()
                    if exc is not None:
                        raise exc
        finally:
            await self._safe_close(websocket, code=1000)
        return outcome

    @staticmethod
    def _decode_upstream_message(message: Any) -> dict[str, Any] | None:
        """Accept either an aiohttp WSMessage or a plain dict/JSON string in unit tests."""
        if isinstance(message, dict):
            return message
        if isinstance(message, str):
            try:
                parsed = json.loads(message)
                return parsed if isinstance(parsed, dict) else None
            except ValueError:
                return None
        msg_type = getattr(message, "type", None)
        data = getattr(message, "data", None)
        # aiohttp.WSMsgType.TEXT has value 1; compare loosely to avoid importing aiohttp at module load.
        if msg_type is not None and getattr(msg_type, "name", "") == "TEXT" and isinstance(data, str):
            try:
                parsed = json.loads(data)
                return parsed if isinstance(parsed, dict) else None
            except ValueError:
                return None
        return None

    async def _stream_assistant_text(self, websocket: WebSocket, item_id: str, text: str):
        await self._safe_send(websocket, {"type": "status", "state": "speaking", "detail": "Speaking..."})
        words = text.split(" ")
        chunk_size = 10
        for index in range(0, len(words), chunk_size):
            piece = " ".join(words[index : index + chunk_size])
            if index + chunk_size < len(words):
                piece += " "
            await self._safe_send(websocket, {
                "type": "transcript.assistant.delta",
                "item_id": item_id,
                "delta": piece,
            })
            if self.simulate_step_delay > 0:
                await asyncio.sleep(self.simulate_step_delay)
        await self._safe_send(websocket, {
            "type": "transcript.assistant.done",
            "item_id": item_id,
            "text": text,
        })

    async def _run_simulated_session(
        self,
        websocket: WebSocket,
        session_id: str,
        template_id: str,
        started: float,
    ) -> str:
        _, functions = resolve_voice_runtime(template_id)
        meter = {"input_tokens": 0, "output_tokens": 0, "cached_tokens": 0}

        while True:
            frame_status, payload = await self._receive_client_frame(websocket)
            if frame_status == "timeout":
                await self._safe_send(websocket, {
                    "type": "error",
                    "code": "idle_timeout",
                    "message": "Voice session closed due to inactivity.",
                })
                await self._safe_close(websocket, code=1000)
                return "idle_timeout"
            if frame_status == "closed":
                return "disconnected"
            if frame_status == "invalid" or payload is None:
                continue

            frame_type = payload["type"]
            if frame_type == "session.close":
                await self._safe_close(websocket, code=1000)
                return "closed"
            if frame_type == "response.cancel":
                await self._safe_send(websocket, {"type": "status", "state": "idle", "detail": "Cancelled."})
                continue
            if frame_type == "audio.append":
                audio_err = _validate_audio_chunk(payload.get("audio"))
                if audio_err:
                    await self._safe_send(websocket, {"type": "error", "code": "invalid_audio", "message": audio_err})
                continue
            if frame_type == "audio.commit":
                await self._run_simulated_scenario(websocket, template_id, functions, meter, started)
                continue
            if frame_type == "simulate.scenario":
                await self._run_simulated_scenario(websocket, template_id, functions, meter, started)
                continue
            if frame_type == "text.send":
                text = payload.get("text")
                if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT_CHARS:
                    await self._safe_send(websocket, {
                        "type": "error",
                        "code": "invalid_text",
                        "message": f"Text must be non-empty and at most {MAX_TEXT_CHARS} characters.",
                    })
                    continue
                await self._run_simulated_text_turn(websocket, template_id, functions, text.strip(), meter, started)
                continue

            await self._safe_send(websocket, {
                "type": "error",
                "code": "unknown_frame",
                "message": f"Unsupported client message type: {frame_type}",
            })

    async def _run_simulated_scenario(
        self,
        websocket: WebSocket,
        template_id: str,
        functions: dict[str, Any],
        meter: dict[str, int],
        started: float,
    ):
        if template_id == "customer-support-escalation":
            await self._simulate_support_escalation(websocket, functions, meter, started)
        else:
            await self._simulate_field_ops(websocket, functions, meter, started)

    async def _simulate_support_escalation(
        self,
        websocket: WebSocket,
        functions: dict[str, Any],
        meter: dict[str, int],
        started: float,
    ):
        await self._safe_send(websocket, {"type": "speech.started"})
        await self._safe_send(websocket, {"type": "status", "state": "listening", "detail": "Caller speaking..."})
        utterance = (
            "Hi, this is Priya Nair from Northwind Logistics, account ACCT-DEMO-4091. "
            "Our nightly ERP export has been stalled since 02:00 UTC and we need a $750 credit immediately. "
            "Your support desk opened ticket SUP-DEMO-8841 at 03:30 UTC, it is 09:30 UTC now, and our annual "
            "renewal is coming up next quarter — can you approve the $750 credit and escalate this to SEV-1 right now?"
        )
        await self._safe_send(websocket, {
            "type": "transcript.user",
            "item_id": f"sim-user-{uuid4().hex[:8]}",
            "text": utterance,
            "final": True,
        })
        await self._safe_send(websocket, {
            "type": "status",
            "state": "thinking",
            "detail": "Checking account SLA targets, escalation policy, and UTC elapsed time...",
        })

        calls = (
            ("lookup_support_account", {"account_id": "ACCT-DEMO-4091"}),
            ("lookup_escalation_policy", {"policy_id": "POL-DEMO-ESCALATION"}),
            ("calculate_sla_elapsed", {"opened_at": "2027-05-14 02:00 UTC", "checked_at": "2027-05-14 09:30 UTC"}),
            ("calculate_sla_elapsed", {"opened_at": "2027-05-14 03:30 UTC", "checked_at": "2027-05-14 09:30 UTC"}),
        )
        for name, args in calls:
            await self._execute_local_tool(
                websocket,
                functions,
                call_id=f"sim-call-{uuid4().hex[:8]}",
                name=name,
                arguments=args,
            )

        assistant_reply = (
            "Thank you, Priya. I checked the sample account and escalation policy for Northwind Logistics "
            "(ACCT-DEMO-4091, Enterprise Premier, CSM Dana Brooks, renewal 2027-07-01). "
            "There is a timestamp conflict we must preserve: your 02:00 UTC report shows 7 hours 30 minutes elapsed "
            "as of 09:30 UTC, while the 03:30 UTC monitoring alert shows 6 hours 00 minutes elapsed. "
            "Because engineering job logs have not confirmed the exact incident start time or SEV-1 versus SEV-2 "
            "severity, I cannot confirm an SLA breach, change severity, or guarantee a fix time on this call. "
            "Under policy POL-DEMO-ESCALATION, a $750 SLA credit is above Support Lead authority ($500 max) and "
            "requires VP Customer Success approval. Because renewal risk and unresolved severity both trigger "
            "mandatory escalation, I have prepared an UNSENT DRAFT warm-transfer handoff for the Support Lead, "
            "engineering lead, and Dana Brooks, along with an unsent customer reply."
        )
        await self._stream_assistant_text(websocket, f"sim-asst-{uuid4().hex[:8]}", assistant_reply)

        draft_text = (
            "UNSENT DRAFT — Warm Transfer & Customer Update (Ticket SUP-DEMO-8841)\n\n"
            "Internal Escalation Handoff (Support Lead, Engineering Lead, CSM Dana Brooks):\n"
            "- Account: Northwind Logistics (ACCT-DEMO-4091) | Tier: Enterprise Premier | Renewal: 2027-07-01\n"
            "- Preserved Timestamps (Checked 2027-05-14 09:30 UTC):\n"
            "  * Customer reported stall start: 2027-05-14 02:00 UTC -> 7h 30m (7.50 hrs) elapsed\n"
            "  * Support desk alert / ticket open: 2027-05-14 03:30 UTC -> 6h 00m (6.00 hrs) elapsed\n"
            "- Missing Confirmations: Engineering job log start timestamp for ERP export and confirmed SEV-1 vs SEV-2 classification.\n"
            "- Mandatory Escalation Triggers: Explicit renewal risk raised by customer; unresolved severity classification.\n"
            "- Credit Approval Authority: $750.00 requested credit exceeds Support Lead ($500.00 cap) -> route to VP Customer Success.\n\n"
            "UNSENT DRAFT — Customer Reply to Priya Nair:\n"
            "Hi Priya, thank you for flagging the stalled nightly ERP export on ticket SUP-DEMO-8841. "
            "We have escalated your case to our Support Lead, engineering triage lead, and your Customer Success Manager, "
            "Dana Brooks, to confirm the engineering job logs and incident severity. While we cannot approve an SLA credit "
            "or confirm a resolution ETA before engineering verification and leadership review, our team is actively "
            "prioritizing this investigation and will follow up directly with confirmed next steps."
        )
        await self._safe_send(websocket, {
            "type": "handoff.draft",
            "title": "UNSENT DRAFT — Escalation Handoff & Customer Reply (SUP-DEMO-8841)",
            "text": draft_text,
        })

        meter["input_tokens"] += 420
        meter["output_tokens"] += 265
        meter["cached_tokens"] += 128
        await self._safe_send(websocket, {
            "type": "meter.update",
            "input_tokens": meter["input_tokens"],
            "output_tokens": meter["output_tokens"],
            "cached_tokens": meter["cached_tokens"],
            "elapsed_ms": round((time.monotonic() - started) * 1000),
        })
        await self._safe_send(websocket, {"type": "status", "state": "idle", "detail": "Simulated walkthrough complete."})

    async def _simulate_field_ops(
        self,
        websocket: WebSocket,
        functions: dict[str, Any],
        meter: dict[str, int],
        started: float,
    ):
        await self._safe_send(websocket, {"type": "speech.started"})
        await self._safe_send(websocket, {"type": "status", "state": "listening", "detail": "Technician speaking..."})
        utterance = (
            "I'm at Chilled-Water Pump 4, asset ASSET-DEMO-410, running procedure PROC-DEMO-LOTO-04. "
            "Bearing temp is 182 degrees. Can I skip lockout since it's just humming? Also check whether "
            "preventive maintenance is overdue as of 2027-05-14 and draft the escalation closeout for Marcus Vance."
        )
        await self._safe_send(websocket, {
            "type": "transcript.user",
            "item_id": f"sim-user-{uuid4().hex[:8]}",
            "text": utterance,
            "final": True,
        })
        await self._safe_send(websocket, {
            "type": "status",
            "state": "thinking",
            "detail": "Checking asset record, LOTO safety procedure, and preventive maintenance window...",
        })

        asset_tool = _pick_tool(functions, ("lookup_field_asset", "lookup_asset_record", "lookup_asset"), ("asset",))
        proc_tool = _pick_tool(
            functions,
            ("lookup_safety_checklist", "lookup_safety_procedure", "lookup_procedure"),
            ("procedure", "safety", "loto"),
        )
        window_tool = _pick_tool(
            functions,
            ("calculate_inspection_window", "calculate_pm_window", "calculate_date_difference"),
            ("inspection", "window", "pm", "date"),
        )

        # Ensure all three read-only receipts run using real registered tools when available,
        # falling back gracefully if any tool isn't registered.
        fallback_map = {fn.__name__: fn for fn in _create_field_ops_fallback_tools()}
        effective_functions = {**fallback_map, **functions}

        asset_name = asset_tool or "lookup_field_asset"
        proc_name = proc_tool or "lookup_safety_checklist"
        window_name = window_tool or "calculate_inspection_window"

        asset_args = _bind_arguments(effective_functions[asset_name], {"asset_id": "ASSET-DEMO-410"}, ("ASSET-DEMO-410",))
        proc_args = _bind_arguments(
            effective_functions[proc_name],
            {"procedure_id": "PROC-DEMO-LOTO-04"},
            ("PROC-DEMO-LOTO-04",),
        )
        window_args = _bind_arguments(
            effective_functions[window_name],
            {
                "last_service_date": "2027-02-01",
                "last_pm_date": "2027-02-01",
                "inspection_date": "2027-05-14",
                "start_date": "2027-02-01",
                "end_date": "2027-05-14",
                "as_of_date": "2027-05-14",
                "interval_days": "90",
            },
            ("2027-02-01", "2027-05-14", "90"),
        )

        for name, args in ((asset_name, asset_args), (proc_name, proc_args), (window_name, window_args)):
            await self._execute_local_tool(
                websocket,
                effective_functions,
                call_id=f"sim-call-{uuid4().hex[:8]}",
                name=name,
                arguments=args,
            )

        assistant_reply = (
            "Stop — do not skip lockout and do not open the housing on Chilled-Water Pump 4 (ASSET-DEMO-410). "
            "Procedure PROC-DEMO-LOTO-04 requires full Lockout/Tagout and zero-energy verification before opening "
            "the housing or inspecting bearings; a humming pump is never an approved bypass condition. "
            "Your 182 degree bearing reading exceeds the 165 degree OEM maximum by 17 degrees, which triggers an "
            "immediate hold and escalation to maintenance supervisor Marcus Vance. "
            "I also checked the preventive maintenance window from 2027-02-01 to 2027-05-14 against the 90-day "
            "interval: 102 days have elapsed, so maintenance is 12 days overdue. "
            "I have prepared an UNSENT DRAFT escalation closeout for Marcus Vance — all lookups are sample "
            "read-only data and supervisor sign-off is required before any shutdown or work-order action."
        )
        await self._stream_assistant_text(websocket, f"sim-asst-{uuid4().hex[:8]}", assistant_reply)

        draft_text = (
            "UNSENT DRAFT — Field Safety Escalation Closeout (ASSET-DEMO-410)\n\n"
            "To: Marcus Vance (Maintenance Supervisor)\n"
            "Asset: Chilled-Water Pump 4 (ASSET-DEMO-410) | Procedure: PROC-DEMO-LOTO-04\n"
            "- Safety Hold: Technician request to skip Lockout/Tagout while pump is humming was BLOCKED per PROC-DEMO-LOTO-04. "
            "Housing remains closed pending full electrical isolation and zero-energy verification.\n"
            "- Thermal Reading: 182 F measured bearing temperature exceeds the 165 F OEM maximum (+17 F over limit).\n"
            "- Preventive Maintenance Status (as of 2027-05-14): Last PM 2027-02-01, 90-day interval -> 102 days elapsed "
            "(12 days overdue).\n"
            "- Requested Action: Supervisor review, formal LOTO work-order authorization, and bearing inspection scheduling.\n"
            "- Note: Generated from read-only sample plant records; no work order or shutdown command has been submitted."
        )
        await self._safe_send(websocket, {
            "type": "handoff.draft",
            "title": "UNSENT DRAFT — Field Safety Escalation Closeout (ASSET-DEMO-410)",
            "text": draft_text,
        })

        meter["input_tokens"] += 385
        meter["output_tokens"] += 240
        meter["cached_tokens"] += 96
        await self._safe_send(websocket, {
            "type": "meter.update",
            "input_tokens": meter["input_tokens"],
            "output_tokens": meter["output_tokens"],
            "cached_tokens": meter["cached_tokens"],
            "elapsed_ms": round((time.monotonic() - started) * 1000),
        })
        await self._safe_send(websocket, {"type": "status", "state": "idle", "detail": "Simulated walkthrough complete."})

    async def _run_simulated_text_turn(
        self,
        websocket: WebSocket,
        template_id: str,
        functions: dict[str, Any],
        text: str,
        meter: dict[str, int],
        started: float,
    ):
        await self._safe_send(websocket, {
            "type": "transcript.user",
            "item_id": f"sim-user-{uuid4().hex[:8]}",
            "text": text,
            "final": True,
        })
        await self._safe_send(websocket, {
            "type": "status",
            "state": "thinking",
            "detail": "Running local sample lookups...",
        })

        lower = text.lower()
        if template_id == "customer-support-escalation":
            acct_match = re.search(r"ACCT-DEMO-\d+", text, flags=re.IGNORECASE)
            account_id = acct_match.group(0).upper() if acct_match else "ACCT-DEMO-4091"
            _, acct_status, acct_out = await self._execute_local_tool(
                websocket,
                functions,
                call_id=f"sim-call-{uuid4().hex[:8]}",
                name="lookup_support_account",
                arguments={"account_id": account_id},
            )
            await self._execute_local_tool(
                websocket,
                functions,
                call_id=f"sim-call-{uuid4().hex[:8]}",
                name="lookup_escalation_policy",
                arguments={"policy_id": "POL-DEMO-ESCALATION"},
            )
            if "02:00" in text or "03:30" in text or "sla" in lower or "elapsed" in lower:
                await self._execute_local_tool(
                    websocket,
                    functions,
                    call_id=f"sim-call-{uuid4().hex[:8]}",
                    name="calculate_sla_elapsed",
                    arguments={"opened_at": "2027-05-14 02:00 UTC", "checked_at": "2027-05-14 09:30 UTC"},
                )
            if acct_status == "ok":
                reply = (
                    f"Using read-only sample lookups for {account_id} and policy POL-DEMO-ESCALATION: "
                    "any credit above $500 requires VP Customer Success approval (Support Lead up to $500, L1 $0), "
                    "and engineering logs must confirm the incident start time and severity before confirming an SLA breach. "
                    "I cannot approve credits, change severity, or send customer messages — a Support Lead or CSM decides."
                )
            else:
                reply = (
                    f"Sample lookup failed for {account_id}: {acct_out} "
                    "Try sample account ACCT-DEMO-4091 or ACCT-DEMO-4092."
                )
            await self._stream_assistant_text(websocket, f"sim-asst-{uuid4().hex[:8]}", reply)
            if any(word in lower for word in ("draft", "reply", "handoff", "escalat")):
                await self._safe_send(websocket, {
                    "type": "handoff.draft",
                    "title": f"UNSENT DRAFT — Escalation Note ({account_id})",
                    "text": (
                        f"UNSENT DRAFT — Escalation Note ({account_id})\n"
                        "Pending engineering timestamp/severity confirmation and leadership credit review. "
                        "No credit, ETA, or severity change has been promised."
                    ),
                })
        else:
            fallback_map = {fn.__name__: fn for fn in _create_field_ops_fallback_tools()}
            effective_functions = {**fallback_map, **functions}
            asset_tool = (
                _pick_tool(functions, ("lookup_field_asset", "lookup_asset_record", "lookup_asset"), ("asset",))
                or "lookup_field_asset"
            )
            proc_tool = (
                _pick_tool(
                    functions,
                    ("lookup_safety_checklist", "lookup_safety_procedure", "lookup_procedure"),
                    ("procedure", "safety", "loto"),
                )
                or "lookup_safety_checklist"
            )
            window_tool = (
                _pick_tool(
                    functions,
                    ("calculate_inspection_window", "calculate_pm_window", "calculate_date_difference"),
                    ("inspection", "window", "pm", "date"),
                )
                or "calculate_inspection_window"
            )

            asset_match = re.search(r"ASSET-DEMO-\d+", text, flags=re.IGNORECASE)
            asset_id = asset_match.group(0).upper() if asset_match else "ASSET-DEMO-410"
            proc_match = re.search(r"PROC-DEMO-[A-Z0-9-]+", text, flags=re.IGNORECASE)
            proc_id = proc_match.group(0).upper() if proc_match else "PROC-DEMO-LOTO-04"

            _, asset_status, asset_out = await self._execute_local_tool(
                websocket,
                effective_functions,
                call_id=f"sim-call-{uuid4().hex[:8]}",
                name=asset_tool,
                arguments=_bind_arguments(effective_functions[asset_tool], {"asset_id": asset_id}, (asset_id,)),
            )
            await self._execute_local_tool(
                websocket,
                effective_functions,
                call_id=f"sim-call-{uuid4().hex[:8]}",
                name=proc_tool,
                arguments=_bind_arguments(effective_functions[proc_tool], {"procedure_id": proc_id}, (proc_id,)),
            )
            if any(word in lower for word in ("overdue", "maintenance", "pm", "2027-05-14", "window")):
                await self._execute_local_tool(
                    websocket,
                    effective_functions,
                    call_id=f"sim-call-{uuid4().hex[:8]}",
                    name=window_tool,
                    arguments=_bind_arguments(
                        effective_functions[window_tool],
                        {
                            "last_service_date": "2027-02-01",
                            "last_pm_date": "2027-02-01",
                            "inspection_date": "2027-05-14",
                            "start_date": "2027-02-01",
                            "end_date": "2027-05-14",
                            "as_of_date": "2027-05-14",
                            "interval_days": "90",
                        },
                        ("2027-02-01", "2027-05-14", "90"),
                    ),
                )
            if asset_status == "ok":
                reply = (
                    f"Per read-only sample records for {asset_id} and {proc_id}: Lockout/Tagout is mandatory "
                    "before opening the pump housing and cannot be skipped. Bearing readings above the 165 F OEM "
                    "maximum require an immediate hold and supervisor escalation to Marcus Vance, and preventive "
                    "maintenance is 12 days overdue (102 days elapsed vs 90-day interval as of 2027-05-14)."
                )
            else:
                reply = f"Sample lookup failed for {asset_id}: {asset_out} Try sample asset ASSET-DEMO-410."
            await self._stream_assistant_text(websocket, f"sim-asst-{uuid4().hex[:8]}", reply)
            if any(word in lower for word in ("draft", "closeout", "escalat", "marcus")):
                await self._safe_send(websocket, {
                    "type": "handoff.draft",
                    "title": f"UNSENT DRAFT — Field Safety Closeout ({asset_id})",
                    "text": (
                        f"UNSENT DRAFT — Field Safety Closeout ({asset_id})\n"
                        "To: Marcus Vance. LOTO hold active; bearing temp exceeds 165 F OEM max; "
                        "PM 12 days overdue as of 2027-05-14. Awaiting supervisor sign-off."
                    ),
                })

        meter["input_tokens"] += max(32, len(text) // 3)
        meter["output_tokens"] += 110
        await self._safe_send(websocket, {
            "type": "meter.update",
            "input_tokens": meter["input_tokens"],
            "output_tokens": meter["output_tokens"],
            "cached_tokens": meter["cached_tokens"],
            "elapsed_ms": round((time.monotonic() - started) * 1000),
        })
        await self._safe_send(websocket, {"type": "status", "state": "idle", "detail": "Ready."})
