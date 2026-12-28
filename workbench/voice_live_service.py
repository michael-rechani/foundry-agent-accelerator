"""Voice Live service: config, admission controls, WebSocket session lifecycle and client frames."""

from __future__ import annotations

import asyncio
import inspect
import json
import os
import threading
import time
from collections import deque
from contextlib import asynccontextmanager, suppress
from typing import Any
from uuid import uuid4

from fastapi import WebSocket, WebSocketDisconnect

from model_budget import ModelBudgets
from voice_live_config import (
    LOGGER,
    FOUNDRY_SCOPE,
    DEFAULT_VOICE_MODEL,
    DEFAULT_API_VERSION,
    SAMPLE_RATE_HZ,
    MAX_CONCURRENT_SESSIONS,
    DEFAULT_IDLE_TIMEOUT_SECONDS,
    DEFAULT_MAX_SESSION_DURATION_SECONDS,
    DEFAULT_SIMULATE_STEP_DELAY,
    MAX_UNCOMMITTED_AUDIO_BYTES,
    MAX_CLIENT_FRAME_BYTES,
    MAX_UPSTREAM_MSG_BYTES,
    MAX_DRAFTED_ITEMS_PER_SESSION,
    MAX_TURNS_PER_SESSION,
    MAX_CLIENT_FRAMES_PER_MINUTE,
    _is_model_router_deployment,
)
from voice_live_tools import VoiceLiveToolsMixin
from voice_live_agents import VOICE_AGENTS, VOICE_AGENT_MAP
from voice_live_relay import VoiceLiveRelayMixin
from voice_live_simulated import VoiceLiveSimulationMixin


class VoiceLiveService(VoiceLiveToolsMixin, VoiceLiveRelayMixin, VoiceLiveSimulationMixin):
    """Manages `/api/voice/config` and `/api/voice/session` WebSocket sessions."""

    def __init__(
        self,
        settings,
        *,
        budgets: ModelBudgets | None = None,
        mcp_plane=None,
        token_provider=None,
        upstream_connector=None,
        max_concurrent_sessions: int = MAX_CONCURRENT_SESSIONS,
        idle_timeout_seconds: float = DEFAULT_IDLE_TIMEOUT_SECONDS,
        max_session_duration_seconds: float = DEFAULT_MAX_SESSION_DURATION_SECONDS,
        max_uncommitted_audio_bytes: int = MAX_UNCOMMITTED_AUDIO_BYTES,
        max_drafted_items_per_session: int = MAX_DRAFTED_ITEMS_PER_SESSION,
        max_turns_per_session: int = MAX_TURNS_PER_SESSION,
        max_client_frames_per_minute: int = MAX_CLIENT_FRAMES_PER_MINUTE,
        max_upstream_msg_bytes: int = MAX_UPSTREAM_MSG_BYTES,
        simulate_step_delay: float = DEFAULT_SIMULATE_STEP_DELAY,
    ):
        self.settings = settings
        self.budgets = budgets
        self.mcp_plane = mcp_plane
        self._token_provider = token_provider
        self._upstream_connector = upstream_connector
        self._credential = None
        self._max_concurrent_sessions = max(1, int(max_concurrent_sessions))
        self._active_sessions = 0
        self._slot_lock = threading.Lock()
        self.idle_timeout_seconds = idle_timeout_seconds
        self.max_session_duration_seconds = max_session_duration_seconds
        self.max_uncommitted_audio_bytes = max(2, int(max_uncommitted_audio_bytes))
        self.max_drafted_items_per_session = max(1, int(max_drafted_items_per_session))
        self.max_turns_per_session = max(1, int(max_turns_per_session))
        self.max_client_frames_per_minute = max(1, int(max_client_frames_per_minute))
        self.max_upstream_msg_bytes = max(1024, int(max_upstream_msg_bytes))
        self.simulate_step_delay = simulate_step_delay

    def _try_acquire_slot(self) -> bool:
        """Atomically reserve one concurrent session slot without queueing."""
        with self._slot_lock:
            if self._active_sessions >= self._max_concurrent_sessions:
                return False
            self._active_sessions += 1
            return True

    def _release_slot(self) -> None:
        with self._slot_lock:
            if self._active_sessions > 0:
                self._active_sessions -= 1

    def _admit_live_turn(self, model: str, template_id: str, *, input_tokens: int = 0) -> int:
        """Check configured ModelBudgets for a live Voice Live turn; return wait seconds or 0."""
        if self.budgets is None:
            return 0
        return self.budgets.try_admit(model, template_id, input_tokens=max(0, int(input_tokens)))

    def _allow_client_frame(self, frame_timestamps: deque[float], *, now: float | None = None) -> bool:
        current = time.monotonic() if now is None else now
        cutoff = current - 60.0
        while frame_timestamps and frame_timestamps[0] <= cutoff:
            frame_timestamps.popleft()
        if len(frame_timestamps) >= self.max_client_frames_per_minute:
            return False
        frame_timestamps.append(current)
        return True

    def effective_model(self) -> str:
        if self.settings.voice_live_model:
            return self.settings.voice_live_model
        creation_model = self.settings.creation.model
        if creation_model and not _is_model_router_deployment(creation_model):
            return creation_model
        return DEFAULT_VOICE_MODEL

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
            async with session.ws_connect(
                url,
                headers=headers,
                heartbeat=20,
                max_msg_size=self.max_upstream_msg_bytes,
            ) as upstream:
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
                    "WORKBENCH_VOICE_LIVE_ENABLED=true. Use practice mode to run the walkthrough locally."
                ),
            })
            await websocket.close(code=1000)
            return

        if not self._try_acquire_slot():
            await websocket.accept()
            await self._safe_send(websocket, {
                "type": "error",
                "code": "busy",
                "message": "Maximum concurrent voice sessions reached. Please retry shortly.",
            })
            await websocket.close(code=1013)
            return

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
            self._release_slot()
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

    async def _receive_client_frame(
        self,
        websocket: WebSocket,
        *,
        deadline: float | None = None,
        frame_timestamps: deque[float] | None = None,
    ) -> tuple[str, dict[str, Any] | None]:
        """Receive and parse one bounded client JSON frame.

        Returns `(status, frame)` where status is one of
        `"ok"`, `"timeout"`, `"session_expired"`, `"closed"`, `"invalid"`.
        """
        wait_timeout = self.idle_timeout_seconds
        waiting_for_deadline = False
        if deadline is not None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return "session_expired", None
            if remaining <= self.idle_timeout_seconds:
                wait_timeout = remaining
                waiting_for_deadline = True

        try:
            message = await asyncio.wait_for(websocket.receive(), timeout=wait_timeout)
        except TimeoutError:
            if waiting_for_deadline or (deadline is not None and time.monotonic() >= deadline):
                return "session_expired", None
            return "timeout", None
        except WebSocketDisconnect:
            return "closed", None
        except RuntimeError:
            return "closed", None

        if not isinstance(message, dict):
            return "closed", None
        message_type = message.get("type")
        if message_type == "websocket.disconnect":
            return "closed", None
        if deadline is not None and time.monotonic() >= deadline:
            return "session_expired", None

        raw_text = message.get("text")
        if message_type != "websocket.receive" or not isinstance(raw_text, str):
            if frame_timestamps is not None and not self._allow_client_frame(frame_timestamps):
                await self._safe_send(websocket, {
                    "type": "error",
                    "code": "rate_limited",
                    "message": "Too many voice frames sent. Slow down and retry.",
                })
                return "invalid", None
            await self._safe_send(websocket, {
                "type": "error",
                "code": "invalid_frame",
                "message": "Client message must be UTF-8 JSON text.",
            })
            return "invalid", None

        if len(raw_text) > MAX_CLIENT_FRAME_BYTES or len(raw_text.encode("utf-8")) > MAX_CLIENT_FRAME_BYTES:
            if frame_timestamps is not None and not self._allow_client_frame(frame_timestamps):
                await self._safe_send(websocket, {
                    "type": "error",
                    "code": "rate_limited",
                    "message": "Too many voice frames sent. Slow down and retry.",
                })
                return "invalid", None
            await self._safe_send(websocket, {
                "type": "error",
                "code": "frame_too_large",
                "message": "Voice control frame exceeds the maximum allowed size.",
            })
            return "invalid", None
        try:
            payload = json.loads(raw_text)
        except ValueError:
            if frame_timestamps is not None and not self._allow_client_frame(frame_timestamps):
                await self._safe_send(websocket, {
                    "type": "error",
                    "code": "rate_limited",
                    "message": "Too many voice frames sent. Slow down and retry.",
                })
                return "invalid", None
            await self._safe_send(websocket, {
                "type": "error",
                "code": "invalid_frame",
                "message": "Client message must be a JSON object.",
            })
            return "invalid", None
        if not isinstance(payload, dict) or not isinstance(payload.get("type"), str):
            if frame_timestamps is not None and not self._allow_client_frame(frame_timestamps):
                await self._safe_send(websocket, {
                    "type": "error",
                    "code": "rate_limited",
                    "message": "Too many voice frames sent. Slow down and retry.",
                })
                return "invalid", None
            await self._safe_send(websocket, {
                "type": "error",
                "code": "invalid_frame",
                "message": "Client message must include a string 'type' field.",
            })
            return "invalid", None
        if (
            frame_timestamps is not None
            and payload["type"] not in {"session.close", "response.cancel"}
            and not self._allow_client_frame(frame_timestamps)
        ):
            await self._safe_send(websocket, {
                "type": "error",
                "code": "rate_limited",
                "message": "Too many voice frames sent. Slow down and retry.",
            })
            return "invalid", None
        return "ok", payload
