"""Verify that tool calls have a matching successful, attributed result.

Supports Responses API `function_call`/`function_call_output` (and `custom_tool_call`/
`custom_tool_call_output` or inline `mcp_call`) items. Never fakes verification: when a
hosted sandbox omits raw tool outputs or fails attribution, the receipt stays unverified
with `output: None`.
"""

import json

_CALL_TO_OUTPUT_TYPES = {
    "function_call": "function_call_output",
    "custom_tool_call": "custom_tool_call_output",
}


def _parse_tool_result(raw_output):
    """Parse a Responses API tool output payload (JSON string, dict, or text-part list)."""
    if isinstance(raw_output, dict):
        return raw_output
    if isinstance(raw_output, list):
        parts = [
            part.get("text")
            for part in raw_output
            if isinstance(part, dict) and isinstance(part.get("text"), str)
        ]
        if not parts:
            return None
        raw_output = "".join(parts)
    if not isinstance(raw_output, str) or not raw_output.strip():
        return None
    try:
        parsed = json.loads(raw_output)
    except (TypeError, ValueError):
        return None
    if isinstance(parsed, str):
        try:
            parsed = json.loads(parsed)
        except (TypeError, ValueError):
            return None
    return parsed if isinstance(parsed, dict) else None


def _apply_verified_result(receipt, tool_name, result, bindings):
    if (
        isinstance(result, dict)
        and result.get("status") == "succeeded"
        and tool_name in bindings
        and result.get("agent") == bindings[tool_name]
        and isinstance(result.get("output"), str)
        and result["output"].strip()
    ):
        receipt.update(verified=True, agent=result["agent"], output=result["output"])


def execution_receipts(output, bindings):
    items = [item for item in output if isinstance(item, dict)]
    calls = [item for item in items if item.get("type") in _CALL_TO_OUTPUT_TYPES]
    receipts = []
    for call in calls:
        call_type = call.get("type")
        output_type = _CALL_TO_OUTPUT_TYPES[call_type]
        call_id = call.get("call_id")
        tool_name = call.get("name", "unknown")
        matching = [
            item for item in items
            if item.get("type") == output_type and item.get("call_id") == call_id
        ]
        unique = bool(call_id) and sum(item.get("call_id") == call_id for item in calls) == 1
        receipt = {"tool": tool_name, "call_id": call_id, "verified": False, "agent": None, "output": None}
        if unique and len(matching) == 1:
            result = _parse_tool_result(matching[0].get("output"))
            _apply_verified_result(receipt, tool_name, result, bindings)
        receipts.append(receipt)

    mcp_calls = [item for item in items if item.get("type") == "mcp_call"]
    for call in mcp_calls:
        call_id = call.get("call_id") or call.get("id")
        tool_name = call.get("name", "unknown")
        unique = bool(call_id) and sum((item.get("call_id") or item.get("id")) == call_id for item in mcp_calls) == 1
        receipt = {"tool": tool_name, "call_id": call_id, "verified": False, "agent": None, "output": None}
        if unique and not call.get("error"):
            result = _parse_tool_result(call.get("output"))
            _apply_verified_result(receipt, tool_name, result, bindings)
        receipts.append(receipt)

    return receipts
