"""Verify that tool calls have a matching successful, attributed result.

Supports Responses API `function_call`/`function_call_output` (and `custom_tool_call`/
`custom_tool_call_output` or inline `mcp_call`) items. Never fakes verification: when a
hosted sandbox omits raw tool outputs or fails attribution, the receipt stays unverified
with `output: None`.
"""

import json
from urllib.parse import urlparse

_CALL_TO_OUTPUT_TYPES = {
    "function_call": "function_call_output",
    "custom_tool_call": "custom_tool_call_output",
}

MAX_SOURCES = 32
_KNOWLEDGE_TOOL = "search_policy_guidance"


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


def _clean_text(value, limit):
    if not isinstance(value, str):
        return None
    cleaned = " ".join(value.split()).strip()
    if not cleaned:
        return None
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: max(1, limit - 1)].rstrip() + "…"


def _safe_http_url(url):
    if not isinstance(url, str):
        return None
    candidate = url.strip()
    if not candidate or len(candidate) > 2048 or any(ord(ch) < 32 or ch.isspace() for ch in candidate):
        return None
    try:
        parsed = urlparse(candidate)
    except ValueError:
        return None
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        return None
    return candidate, parsed.hostname.lower()


def _extract_embedded_json(raw_text):
    """Parse a raw JSON object or a leading description line followed by a JSON object."""
    if isinstance(raw_text, dict):
        return raw_text
    if not isinstance(raw_text, str) or not raw_text.strip():
        return None
    stripped = raw_text.strip()
    for candidate in (stripped, stripped.split("\n", 1)[1].strip() if "\n" in stripped else ""):
        if not candidate or not candidate.startswith("{"):
            continue
        try:
            parsed = json.loads(candidate)
        except (TypeError, ValueError):
            continue
        if isinstance(parsed, dict):
            return parsed
    return None


def _human_tool_title(tool_name):
    if not isinstance(tool_name, str) or not tool_name.strip():
        return "Verified tool"
    words = [part for part in tool_name.replace("-", "_").split("_") if part]
    if not words:
        return "Verified tool"
    return " ".join([words[0].capitalize(), *words[1:]])


def _summarize_tool_output(raw_output):
    if not isinstance(raw_output, str) or not raw_output.strip():
        return None
    first_line = raw_output.strip().splitlines()[0].strip()
    embedded = _extract_embedded_json(raw_output)
    highlights = []
    if isinstance(embedded, dict):
        for key in (
            "customer_id", "account_id", "vendor", "vendor_id", "invoice_id", "po_number",
            "order_id", "contract_id", "sku", "status", "risk_level", "decision", "summary",
        ):
            val = embedded.get(key)
            if isinstance(val, (str, int, float)) and not isinstance(val, bool) and str(val).strip():
                highlights.append(f"{key.replace('_', ' ')}: {val}")
            if len(highlights) >= 3:
                break
    if highlights:
        return _clean_text(" · ".join(highlights), 240)
    if first_line and not first_line.startswith("{"):
        return _clean_text(first_line, 240)
    return None


def _knowledge_entries_from_payload(payload):
    if not isinstance(payload, dict):
        return []
    matches = payload.get("matches")
    if not isinstance(matches, list):
        return []
    default_index = _clean_text(payload.get("index_name"), 128)
    entries = []
    for match in matches:
        if not isinstance(match, dict):
            continue
        source_id = _clean_text(match.get("source_id"), 64)
        title = _clean_text(match.get("title"), 200) or source_id
        if not title:
            continue
        classification = "Restricted" if match.get("classification") == "Restricted" else "Internal"
        entry = {
            "kind": "knowledge",
            "title": title,
            "classification": classification,
        }
        if source_id:
            entry["source_id"] = source_id
        domain = _clean_text(match.get("domain"), 64)
        if domain:
            entry["domain"] = domain
        index_name = _clean_text(match.get("index_name"), 128) or default_index
        if index_name:
            entry["index_name"] = index_name
        effective_date = _clean_text(match.get("effective_date"), 32)
        if effective_date:
            entry["effective_date"] = effective_date
        excerpt = _clean_text(match.get("excerpt"), 320)
        if excerpt:
            entry["excerpt"] = excerpt
        entries.append(entry)
    return entries


def extract_sources(output, receipts=None):
    """Extract deduplicated structured grounding sources from Responses API output and receipts.

    Produces three understated source kinds:
    - ``knowledge``: Private Azure AI Search / curated policy excerpts (Internal or Restricted)
    - ``web``: Public Foundry Web Search URL citations (validated http/https only)
    - ``tool``: Concise summaries for verified non-search tool receipts
    """
    items = [item for item in (output or ()) if isinstance(item, dict)]
    receipt_list = [r for r in (receipts or ()) if isinstance(r, dict)]

    knowledge_sources = []
    seen_knowledge = set()
    for receipt in receipt_list:
        if not receipt.get("verified") or receipt.get("tool") != _KNOWLEDGE_TOOL:
            continue
        payload = _extract_embedded_json(receipt.get("output"))
        for entry in _knowledge_entries_from_payload(payload):
            dedupe_key = (entry.get("source_id") or entry["title"], entry.get("index_name") or "")
            if dedupe_key in seen_knowledge:
                continue
            seen_knowledge.add(dedupe_key)
            knowledge_sources.append(entry)

    web_sources = []
    seen_urls = set()
    saw_web_search = False

    def add_web_citation(raw_url, raw_title=None, raw_excerpt=None):
        safe = _safe_http_url(raw_url)
        if safe is None:
            return
        normalized_url, hostname = safe
        if normalized_url in seen_urls:
            return
        seen_urls.add(normalized_url)
        entry = {
            "kind": "web",
            "title": _clean_text(raw_title, 200) or hostname,
            "url": normalized_url,
            "domain": hostname[:256],
        }
        excerpt = _clean_text(raw_excerpt, 320)
        if excerpt:
            entry["excerpt"] = excerpt
        web_sources.append(entry)

    for item in items:
        item_type = item.get("type")
        if item_type == "message":
            for part in item.get("content") or ():
                if not isinstance(part, dict) or part.get("type") != "output_text":
                    continue
                for annotation in part.get("annotations") or ():
                    if not isinstance(annotation, dict) or annotation.get("type") != "url_citation":
                        continue
                    add_web_citation(
                        annotation.get("url"),
                        annotation.get("title"),
                        annotation.get("snippet") or annotation.get("excerpt"),
                    )
        elif item_type == "web_search_call":
            if item.get("status") != "failed":
                saw_web_search = True
            action = item.get("action")
            if isinstance(action, dict) and isinstance(action.get("sources"), list):
                for source in action["sources"]:
                    if isinstance(source, dict):
                        add_web_citation(source.get("url"), source.get("title"))

    if saw_web_search and not web_sources:
        web_sources.append({
            "kind": "web",
            "title": "Public web search",
            "domain": "web",
            "excerpt": "Grounded with Foundry Web Search.",
        })

    tool_sources = []
    seen_tools = set()
    for receipt in receipt_list:
        if not receipt.get("verified"):
            continue
        tool_name = receipt.get("tool")
        if not isinstance(tool_name, str) or not tool_name or tool_name == _KNOWLEDGE_TOOL:
            continue
        excerpt = _summarize_tool_output(receipt.get("output"))
        dedupe_key = (tool_name, excerpt or "")
        if dedupe_key in seen_tools:
            continue
        seen_tools.add(dedupe_key)
        entry = {
            "kind": "tool",
            "tool": tool_name[:128],
            "title": _human_tool_title(tool_name),
        }
        agent = _clean_text(receipt.get("agent"), 128)
        if agent:
            entry["agent"] = agent
        if excerpt:
            entry["excerpt"] = excerpt
        tool_sources.append(entry)

    return merge_sources([knowledge_sources, web_sources, tool_sources])


def merge_sources(source_groups):
    """Deduplicate and bound multiple source lists (e.g., across multi-specialist branches)."""
    merged = []
    seen = set()
    for group in source_groups:
        for entry in group or ():
            if not isinstance(entry, dict):
                continue
            kind = entry.get("kind")
            if kind == "knowledge":
                key = ("knowledge", entry.get("source_id") or entry.get("title"), entry.get("index_name") or "")
            elif kind == "web":
                key = ("web", entry.get("url") or entry.get("title"))
            elif kind == "tool":
                key = ("tool", entry.get("tool") or entry.get("title"), entry.get("excerpt") or "")
            else:
                continue
            if key in seen:
                continue
            seen.add(key)
            merged.append(entry)
            if len(merged) >= MAX_SOURCES:
                return merged
    return merged
