"""Voice Live handoff drafts: the staging tool and UNSENT DRAFT extraction."""

from __future__ import annotations

import json
import re


from library_preview import PREVIEW_AGENT


def _default_draft_title(template_id: str) -> str:
    if template_id == "customer-support-escalation":
        return "UNSENT DRAFT — Escalation Handoff & Customer Reply"
    if template_id == "purchasing-order-assistant":
        return "UNSENT DRAFT — Purchase Request Summary"
    return "UNSENT DRAFT — Review Handoff"


def _clean_draft_heading(line: str) -> str:
    return re.sub(r"\s+", " ", line).strip(" #*:-—–")


def _strip_duplicate_title_from_body(title: str, body: str) -> str:
    cleaned = body.strip()
    lines = cleaned.splitlines()
    if len(lines) <= 1:
        return cleaned
    first_norm = _clean_draft_heading(lines[0]).casefold()
    title_norm = _clean_draft_heading(title).casefold()
    title_suffix = re.sub(r"^unsent\s+draft(?:\s*[—–:-]\s*|\s+)", "", title_norm).strip()
    if first_norm and first_norm in {title_norm, title_suffix}:
        remainder = "\n".join(lines[1:]).lstrip("\n").strip()
        if remainder:
            return remainder
    return cleaned


def _normalize_handoff_draft(title: str, body: str, template_id: str) -> dict[str, str]:
    raw_title = re.sub(r"\s+", " ", (title or "").strip()).strip(" #*:-")
    if not raw_title:
        clean_title = _default_draft_title(template_id)
    elif re.match(r"^UNSENT\s+DRAFT\b", raw_title, flags=re.IGNORECASE):
        suffix = re.sub(r"^UNSENT\s+DRAFT\s*(?:[—–:-]+\s*)?", "", raw_title, flags=re.IGNORECASE).strip()
        clean_title = f"UNSENT DRAFT — {suffix}" if suffix else _default_draft_title(template_id)
    else:
        clean_title = f"UNSENT DRAFT — {raw_title}"
    clean_title = clean_title[:140].rstrip(" -—–:")
    clean_body = _strip_duplicate_title_from_body(clean_title, body or "")
    return {"title": clean_title, "text": clean_body}


def _create_handoff_draft_tool(template_id: str):
    def stage_handoff_draft(title: str, body: str) -> str:
        """Stage an UNSENT DRAFT handoff, customer update, or closeout note in the on-screen draft panel for human review. Never sends or logs anything. Read-only."""
        if not isinstance(title, str) or not title.strip():
            raise ValueError("title must be a non-empty string")
        if not isinstance(body, str) or not body.strip():
            raise ValueError("body must be a non-empty string")
        draft = _normalize_handoff_draft(title, body, template_id)
        return json.dumps({
            "status": "succeeded",
            "agent": PREVIEW_AGENT,
            "simulation": True,
            "output": (
                "UNSENT DRAFT staged on screen for human review. Nothing was sent or submitted.\n"
                + json.dumps(draft, sort_keys=True)
            ),
        })

    return stage_handoff_draft


def extract_handoff_draft(text: str, template_id: str) -> dict[str, str] | None:
    """Extract an UNSENT DRAFT section from assistant output when present, without duplicating the title in the body."""
    if not isinstance(text, str):
        return None
    # Match an explicit uppercase UNSENT DRAFT marker anywhere, or a line-leading case-insensitive heading.
    match = re.search(r"UNSENT DRAFT", text)
    if not match:
        match = re.search(r"^[ \t#*>-]*UNSENT DRAFT\b", text, flags=re.IGNORECASE | re.MULTILINE)
    if not match:
        return None
    line_start = text.rfind("\n", 0, match.start())
    line_prefix = text[line_start + 1 : match.start()]
    start_index = (0 if line_start == -1 else line_start + 1) if not line_prefix.strip(" #*>:-") else match.start()
    draft_text = text[start_index:].strip()
    if not draft_text:
        return None

    lines = draft_text.splitlines()
    if len(lines) > 1:
        first_line = lines[0].strip(" #*:-")
        rest = "\n".join(lines[1:]).lstrip("\n").strip()
        if first_line and len(first_line) <= 120 and rest:
            return _normalize_handoff_draft(first_line, rest, template_id)
        stripped = re.sub(r"^[#*>\-\s]*UNSENT\s+DRAFT[\s—–:-]*", "", draft_text, flags=re.IGNORECASE).strip()
        return _normalize_handoff_draft(_default_draft_title(template_id), stripped or draft_text, template_id)

    single = lines[0].strip(" #*")
    # Single-line inline form like "UNSENT DRAFT Site lead closeout note: To Marcus Vance..."
    colon_match = re.match(
        r"^(UNSENT\s+DRAFT(?:\s*[—–-]\s*|\s+)[^:\n]{2,90}?)\s*:\s*(.+)$",
        single,
        flags=re.IGNORECASE,
    )
    if colon_match and colon_match.group(2).strip():
        return _normalize_handoff_draft(colon_match.group(1), colon_match.group(2), template_id)
    bare_colon = re.match(r"^UNSENT\s+DRAFT\s*:\s*(.+)$", single, flags=re.IGNORECASE)
    if bare_colon and bare_colon.group(1).strip():
        return _normalize_handoff_draft(_default_draft_title(template_id), bare_colon.group(1), template_id)
    dash_match = re.match(r"^UNSENT\s+DRAFT\s*(?:[—–]| - )\s*(.+)$", single, flags=re.IGNORECASE)
    if dash_match and len(dash_match.group(1).strip()) >= 20:
        return _normalize_handoff_draft(_default_draft_title(template_id), dash_match.group(1), template_id)
    return None
