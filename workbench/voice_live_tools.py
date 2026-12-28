"""Voice Live local tools: function-tool specs, tool execution and receipts."""

from __future__ import annotations

import asyncio
import inspect
import json
import time
from typing import Any

from fastapi import WebSocket

from library_preview import run_tool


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


class VoiceLiveToolsMixin:
    """Runs local read-only demo tools for live and practice sessions and emits their receipts."""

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
        try:
            raw_output = await asyncio.to_thread(run_tool, functions, {"name": name, "arguments": serialized_args})
        except asyncio.CancelledError:
            await self._safe_send(websocket, {
                "type": "tool.receipt",
                "call_id": call_id,
                "name": name,
                "arguments": arguments,
                "output": "Interrupted before the lookup finished.",
                "status": "error",
                "duration_ms": round((time.monotonic() - started) * 1000),
            })
            raise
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
