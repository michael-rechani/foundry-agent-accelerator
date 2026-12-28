"""Voice Live live relay: bridges the browser WebSocket to the Foundry Voice Live Realtime WebSocket."""

from __future__ import annotations

import asyncio
import json
import time
from collections import deque
from typing import Any
from uuid import uuid4

from fastapi import WebSocket

from model_budget import estimate_input_tokens
from voice_live_config import (
    LOGGER,
    MAX_UPSTREAM_MSG_BYTES,
    MAX_TEXT_CHARS,
    MAX_TOOL_CALLS_PER_TURN,
    HANDOFF_DRAFT_TOOL_NAME,
    MAX_BUFFERED_TRANSCRIPT_CHARS,
    INTERRUPTED_DETAIL,
)
from voice_live_drafts import _normalize_handoff_draft, extract_handoff_draft
from voice_live_agents import VOICE_AGENT_MAP, resolve_voice_runtime
from voice_live_protocol import (
    _AUDIO_DELTA_EVENTS,
    _AUDIO_DONE_EVENTS,
    _TRANSCRIPT_DELTA_EVENTS,
    _AUDIO_TRANSCRIPT_DONE_EVENTS,
    _TRANSCRIPT_DONE_EVENTS,
    build_voice_live_ws_url,
    build_session_update_payload,
    _extract_item_text,
    _decode_audio_chunk,
    _sanitize_upstream_error,
)


class VoiceLiveRelayMixin:
    """Live-mode session: upstream auth/connect, stream bridging and upstream message decoding."""

    async def _run_live_session(
        self,
        websocket: WebSocket,
        session_id: str,
        template_id: str,
        agent_profile: dict[str, Any],
        model: str,
        started: float,
    ) -> str:
        instructions, functions = resolve_voice_runtime(template_id, mcp_plane=self.mcp_plane)
        api_version = self.effective_api_version()
        try:
            url = build_voice_live_ws_url(
                self.settings.endpoint,
                api_version=api_version,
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
                    model=model,
                    api_version=api_version,
                )
                await upstream.send_json(session_update)
                outcome = await self._bridge_live_streams(
                    websocket,
                    upstream,
                    template_id=template_id,
                    model=model,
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
        await self._safe_close(websocket, code=1000)
        return outcome

    async def _bridge_live_streams(
        self,
        websocket: WebSocket,
        upstream: Any,
        *,
        template_id: str,
        model: str,
        functions: dict[str, Any],
        started: float,
    ) -> str:
        stop_event = asyncio.Event()
        outcome = "completed"
        usage_totals = {"input_tokens": 0, "output_tokens": 0, "cached_tokens": 0}
        state = {
            "current": "idle",
            "tool_calls_this_turn": 0,
            "uncommitted_audio_bytes": 0,
            "turns_used": 0,
            "manual_commit_pending": False,
            "response_in_progress": False,
            "pending_tool_response": False,
            "turn_staged_draft": False,
            "interrupted": False,
        }
        active_response_id = ""
        cancelled_response_ids: set[str] = set()
        item_response_ids: dict[str, str] = {}
        late_event_types = (
            _AUDIO_DELTA_EVENTS
            | _AUDIO_DONE_EVENTS
            | _TRANSCRIPT_DELTA_EVENTS
            | {"response.function_call_arguments.done"}
        )
        drafted_items: set[str] = set()
        item_phases: dict[str, str] = {}
        item_transcripts: dict[str, list[str]] = {}
        function_call_names: dict[str, str] = {}
        frame_timestamps: deque[float] = deque()
        deadline = started + self.max_session_duration_seconds

        def remember(mapping: dict[str, str], key: str, value: str, *, limit: int = 256) -> None:
            if key and value:
                if key not in mapping and len(mapping) >= limit:
                    mapping.pop(next(iter(mapping)))
                mapping[key] = value

        def append_transcript_delta(item_id: str, delta: str) -> None:
            if not item_id or not delta:
                return
            if item_id not in item_transcripts and len(item_transcripts) >= 256:
                item_transcripts.pop(next(iter(item_transcripts)))
            chunks = item_transcripts.setdefault(item_id, [])
            if sum(len(chunk) for chunk in chunks) + len(delta) <= MAX_BUFFERED_TRANSCRIPT_CHARS:
                chunks.append(delta)

        async def emit_handoff_draft(draft_key: str, draft: dict[str, str]) -> bool:
            if (
                draft_key in drafted_items
                or len(drafted_items) >= self.max_drafted_items_per_session
                or not draft.get("text")
            ):
                return False
            drafted_items.add(draft_key)
            await self._safe_send(websocket, {"type": "handoff.draft", **draft})
            return True

        def is_cancelled(response_id: str) -> bool:
            return state["interrupted"] or response_id in cancelled_response_ids

        async def maybe_extract_inline_draft(item_id: str, text: str, phase: str, response_id: str) -> None:
            if is_cancelled(response_id) or state["turn_staged_draft"] or phase == "commentary" or not text:
                return
            draft = extract_handoff_draft(text, template_id)
            if draft is not None:
                await emit_handoff_draft(item_id, draft)

        async def set_status(new_state: str, detail: str):
            state["current"] = new_state
            await self._safe_send(websocket, {"type": "status", "state": new_state, "detail": detail})

        async def reject_if_over_turn_or_budget(input_tokens: int) -> bool:
            if state["turns_used"] >= self.max_turns_per_session:
                await self._safe_send(websocket, {
                    "type": "error",
                    "code": "turn_limit_reached",
                    "message": "Maximum turns reached for this voice session. Start a new session to continue.",
                })
                return True
            wait = self._admit_live_turn(model, template_id, input_tokens=input_tokens)
            if wait > 0:
                await self._safe_send(websocket, {
                    "type": "error",
                    "code": "rate_limit_exceeded",
                    "retry_after": wait,
                    "message": f"The voice model deployment is temporarily at its configured limit. Retry in {wait}s.",
                })
                return True
            state["turns_used"] += 1
            return False

        async def client_to_upstream():
            nonlocal outcome
            while not stop_event.is_set():
                frame_status, payload = await self._receive_client_frame(
                    websocket,
                    deadline=deadline,
                    frame_timestamps=frame_timestamps,
                )
                if frame_status == "session_expired":
                    outcome = "max_duration"
                    await self._safe_send(websocket, {
                        "type": "error",
                        "code": "session_expired",
                        "message": "Voice session reached the maximum allowed duration.",
                    })
                    stop_event.set()
                    return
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
                    chunk_bytes, audio_err = _decode_audio_chunk(payload.get("audio"))
                    if audio_err:
                        await self._safe_send(websocket, {"type": "error", "code": "invalid_audio", "message": audio_err})
                        continue
                    if state["uncommitted_audio_bytes"] + chunk_bytes > self.max_uncommitted_audio_bytes:
                        await self._safe_send(websocket, {
                            "type": "error",
                            "code": "audio_buffer_full",
                            "message": "Uncommitted audio buffer limit reached. Commit or cancel before sending more audio.",
                        })
                        continue
                    state["uncommitted_audio_bytes"] += chunk_bytes
                    await upstream.send_json({"type": "input_audio_buffer.append", "audio": payload["audio"]})
                elif frame_type == "audio.commit":
                    audio_input_tokens = max(0, state["uncommitted_audio_bytes"] // 150)
                    if await reject_if_over_turn_or_budget(audio_input_tokens):
                        continue
                    state["uncommitted_audio_bytes"] = 0
                    state["manual_commit_pending"] = True
                    state["tool_calls_this_turn"] = 0
                    state["pending_tool_response"] = False
                    state["turn_staged_draft"] = False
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
                    if await reject_if_over_turn_or_budget(estimate_input_tokens(text)):
                        continue
                    state["tool_calls_this_turn"] = 0
                    state["pending_tool_response"] = False
                    state["turn_staged_draft"] = False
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
                    if await reject_if_over_turn_or_budget(estimate_input_tokens(utterance)):
                        continue
                    state["tool_calls_this_turn"] = 0
                    state["pending_tool_response"] = False
                    state["turn_staged_draft"] = False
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
                    if active_response_id:
                        cancelled_response_ids.add(active_response_id)
                    state["uncommitted_audio_bytes"] = 0
                    state["manual_commit_pending"] = False
                    state["response_in_progress"] = False
                    state["pending_tool_response"] = False
                    state["interrupted"] = True
                    await upstream.send_json({"type": "response.cancel"})
                    await set_status("listening", INTERRUPTED_DETAIL)
                elif frame_type == "session.close":
                    outcome = "closed"
                    stop_event.set()
                    return
                else:
                    await self._safe_send(websocket, {
                        "type": "error",
                        "code": "unknown_frame",
                        "message": "Unsupported client message type.",
                    })

        async def upstream_to_client():
            nonlocal active_response_id
            async for message in upstream:
                if stop_event.is_set():
                    break
                if getattr(getattr(message, "type", None), "name", "") == "ERROR":
                    raise RuntimeError("Voice Live upstream WebSocket failed.")
                event = self._decode_upstream_message(message, max_msg_bytes=self.max_upstream_msg_bytes)
                if event is None:
                    continue
                event_type = event.get("type")
                response = event.get("response") if isinstance(event.get("response"), dict) else {}
                item = event.get("item") if isinstance(event.get("item"), dict) else {}
                item_id = str(event.get("item_id") or item.get("id") or "")
                explicit_response_id = str(response.get("id") or event.get("response_id") or "")
                response_id = explicit_response_id or item_response_ids.get(item_id, "") or active_response_id
                if event_type in late_event_types and is_cancelled(response_id):
                    continue
                if event_type == "input_audio_buffer.speech_started":
                    state["tool_calls_this_turn"] = 0
                    state["pending_tool_response"] = False
                    state["turn_staged_draft"] = False
                    await self._safe_send(websocket, {"type": "speech.started"})
                    await set_status("listening", "Listening...")
                elif event_type == "input_audio_buffer.speech_stopped":
                    if state["manual_commit_pending"]:
                        state["manual_commit_pending"] = False
                        await set_status("thinking", "Processing speech...")
                    else:
                        audio_input_tokens = max(0, state["uncommitted_audio_bytes"] // 150)
                        state["uncommitted_audio_bytes"] = 0
                        if await reject_if_over_turn_or_budget(audio_input_tokens):
                            await upstream.send_json({"type": "response.cancel"})
                            await set_status("idle", "Ready.")
                        else:
                            await set_status("thinking", "Processing speech...")
                elif event_type == "input_audio_buffer.committed":
                    state["uncommitted_audio_bytes"] = 0
                    state["manual_commit_pending"] = False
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
                elif event_type == "conversation.item.input_audio_transcription.failed":
                    code, _ = _sanitize_upstream_error(event)
                    LOGGER.warning(json.dumps({
                        "event": "workbench_voice_transcription_failed",
                        "template_id": template_id,
                        "error_code": code,
                    }))
                elif event_type == "response.created":
                    if explicit_response_id in cancelled_response_ids:
                        continue
                    active_response_id = explicit_response_id
                    state["response_in_progress"] = True
                    state["pending_tool_response"] = False
                    state["interrupted"] = False
                elif event_type in {"response.output_item.added", "response.output_item.done"}:
                    if item:
                        remember(item_response_ids, item_id, response_id)
                        phase = item.get("phase")
                        if isinstance(phase, str) and phase.strip():
                            remember(item_phases, item_id, phase.strip().lower())
                        if item.get("type") == "function_call":
                            fn_name = str(item.get("name") or "").strip()
                            fn_call_id = str(item.get("call_id") or "")
                            remember(function_call_names, fn_call_id, fn_name)
                            remember(function_call_names, item_id, fn_name)
                        elif (
                            event_type == "response.output_item.done"
                            and item.get("type") == "message"
                            and item.get("role") == "assistant"
                        ):
                            buffered = "".join(item_transcripts.pop(item_id, ())) if item_id else ""
                            item_text = _extract_item_text(item) or buffered
                            resolved_phase = str(phase or item_phases.get(item_id) or "").strip().lower()
                            await maybe_extract_inline_draft(
                                item_id or f"item:{uuid4().hex[:8]}",
                                item_text,
                                resolved_phase,
                                response_id,
                            )
                elif event_type in _AUDIO_DELTA_EVENTS:
                    delta = event.get("delta")
                    if isinstance(delta, str) and delta:
                        if state["current"] != "speaking":
                            await set_status("speaking", "Speaking...")
                        await self._safe_send(websocket, {"type": "audio.delta", "audio": delta})
                elif event_type in _AUDIO_DONE_EVENTS:
                    await self._safe_send(websocket, {"type": "audio.done"})
                elif event_type in _TRANSCRIPT_DELTA_EVENTS:
                    delta = event.get("delta")
                    if isinstance(delta, str) and delta:
                        item_id = str(event.get("item_id") or "")
                        remember(item_response_ids, item_id, response_id)
                        append_transcript_delta(item_id, delta)
                        await self._safe_send(websocket, {
                            "type": "transcript.assistant.delta",
                            "item_id": item_id,
                            "delta": delta,
                        })
                elif event_type in _TRANSCRIPT_DONE_EVENTS:
                    item_id = str(event.get("item_id") or str(uuid4()))
                    if event_type in _AUDIO_TRANSCRIPT_DONE_EVENTS:
                        raw_text = event.get("transcript") if isinstance(event.get("transcript"), str) else event.get("text")
                    else:
                        raw_text = event.get("text") if isinstance(event.get("text"), str) else event.get("transcript")
                    buffered = "".join(item_transcripts.pop(item_id, ()))
                    text = raw_text if isinstance(raw_text, str) and raw_text else buffered
                    await self._safe_send(websocket, {
                        "type": "transcript.assistant.done",
                        "item_id": item_id,
                        "text": text,
                    })
                    phase = str(event.get("phase") or item_phases.get(item_id) or "").strip().lower()
                    await maybe_extract_inline_draft(item_id, text, phase, response_id)
                elif event_type == "response.function_call_arguments.done":
                    state["tool_calls_this_turn"] += 1
                    call_id = str(event.get("call_id") or str(uuid4()))
                    item_id = str(event.get("item_id") or "")
                    name = str(
                        event.get("name")
                        or function_call_names.get(call_id)
                        or function_call_names.get(item_id)
                        or ""
                    )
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
                        raw_output, receipt_status, _ = await self._execute_local_tool(
                            websocket,
                            functions,
                            call_id=call_id,
                            name=name,
                            arguments=parsed_args,
                            raw_arguments=raw_args_str,
                        )
                        if name == HANDOFF_DRAFT_TOOL_NAME and receipt_status == "ok" and not is_cancelled(response_id):
                            draft = _normalize_handoff_draft(
                                str(parsed_args.get("title") or ""),
                                str(parsed_args.get("body") or ""),
                                template_id,
                            )
                            if await emit_handoff_draft(f"tool:{call_id}", draft):
                                state["turn_staged_draft"] = True
                    await upstream.send_json({
                        "type": "conversation.item.create",
                        "item": {
                            "type": "function_call_output",
                            "call_id": call_id,
                            "output": raw_output,
                        },
                    })
                    if state["response_in_progress"]:
                        state["pending_tool_response"] = True
                    else:
                        await upstream.send_json({"type": "response.create"})
                    await set_status("thinking", "Synthesizing response...")
                elif event_type == "response.done":
                    response_status = str(response.get("status") or "").strip().lower()
                    if response_status == "cancelled" and response_id:
                        cancelled_response_ids.add(response_id)
                    stale_cancel = (
                        response_id in cancelled_response_ids
                        and bool(active_response_id)
                        and response_id != active_response_id
                    )
                    if not stale_cancel:
                        state["manual_commit_pending"] = False
                        state["response_in_progress"] = False
                    usage = response.get("usage") if isinstance(response.get("usage"), dict) else None
                    if usage:
                        input_tokens = usage.get("input_tokens")
                        output_tokens = usage.get("output_tokens")
                        input_details = usage.get("input_token_details")
                        if not isinstance(input_details, dict):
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
                    can_extract_draft = response_status != "cancelled" and not is_cancelled(response_id)
                    output_items = response.get("output") if isinstance(response.get("output"), list) else []
                    for item in output_items:
                        if isinstance(item, dict) and item.get("type") == "message" and item.get("role") == "assistant":
                            item_id = str(item.get("id") or "")
                            buffered = "".join(item_transcripts.pop(item_id, ())) if item_id else ""
                            if can_extract_draft:
                                await maybe_extract_inline_draft(
                                    item_id or f"done:{uuid4().hex[:8]}",
                                    _extract_item_text(item) or buffered,
                                    str(item.get("phase") or item_phases.get(item_id) or "").strip().lower(),
                                    response_id,
                                )
                    for remaining_id, chunks in list(item_transcripts.items()):
                        owner_id = item_response_ids.get(remaining_id, "")
                        if owner_id != response_id and (owner_id or stale_cancel):
                            continue
                        del item_transcripts[remaining_id]
                        if can_extract_draft:
                            resolved_phase = str(item_phases.get(remaining_id) or "").strip().lower()
                            await maybe_extract_inline_draft(remaining_id, "".join(chunks), resolved_phase, response_id)
                    if stale_cancel:
                        continue
                    is_tool_call_response = response_status in {"", "completed"} and any(
                        isinstance(item, dict) and item.get("type") == "function_call"
                        for item in output_items
                    )
                    if response_status == "failed":
                        state["pending_tool_response"] = False
                        status_details = response.get("status_details")
                        err_payload = status_details if isinstance(status_details, dict) else {}
                        code, safe_message = _sanitize_upstream_error(err_payload)
                        await self._safe_send(websocket, {"type": "error", "code": code, "message": safe_message})
                        await set_status("idle", "Ready.")
                    elif response_status == "cancelled":
                        state["pending_tool_response"] = False
                        if state["interrupted"]:
                            await set_status("listening", INTERRUPTED_DETAIL)
                        else:
                            await set_status("idle", "Ready.")
                    elif state["pending_tool_response"]:
                        state["pending_tool_response"] = False
                        await upstream.send_json({"type": "response.create"})
                        await set_status("thinking", "Synthesizing response...")
                    elif not is_tool_call_response:
                        await set_status("idle", "Ready.")
                elif event_type == "error":
                    code, safe_message = _sanitize_upstream_error(event)
                    await self._safe_send(websocket, {"type": "error", "code": code, "message": safe_message})
            stop_event.set()

        client_task = asyncio.create_task(client_to_upstream())
        upstream_task = asyncio.create_task(upstream_to_client())
        tasks = (client_task, upstream_task)
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            stop_event.set()
            for task in tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        for task in tasks:
            if not task.cancelled():
                task.result()
        return outcome

    @staticmethod
    def _decode_upstream_message(message: Any, *, max_msg_bytes: int = MAX_UPSTREAM_MSG_BYTES) -> dict[str, Any] | None:
        """Accept either an aiohttp WSMessage or a plain dict/JSON string in unit tests."""
        if isinstance(message, dict):
            return message
        if isinstance(message, str):
            if len(message) > max_msg_bytes or len(message.encode("utf-8")) > max_msg_bytes:
                return None
            try:
                parsed = json.loads(message)
                return parsed if isinstance(parsed, dict) else None
            except ValueError:
                return None
        msg_type = getattr(message, "type", None)
        data = getattr(message, "data", None)
        # aiohttp.WSMsgType.TEXT has value 1; compare loosely to avoid importing aiohttp at module load.
        if msg_type is not None and getattr(msg_type, "name", "") == "TEXT" and isinstance(data, str):
            if len(data) > max_msg_bytes or len(data.encode("utf-8")) > max_msg_bytes:
                return None
            try:
                parsed = json.loads(data)
                return parsed if isinstance(parsed, dict) else None
            except ValueError:
                return None
        return None
