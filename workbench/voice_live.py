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
import threading
import time
from collections import deque
from contextlib import asynccontextmanager, suppress
from copy import deepcopy
from datetime import date
from typing import Any
from urllib.parse import urlencode, urlparse
from uuid import uuid4

from fastapi import WebSocket, WebSocketDisconnect

from agent_runtime.demo_tools import TEMPLATE_IDS, create_demo_tools
from agent_templates import ANSWER_LAYOUT, TEMPLATE_METADATA, TEMPLATES
from library_preview import PREVIEW_AGENT, run_tool
from model_budget import ModelBudgets, estimate_input_tokens

LOGGER = logging.getLogger("uvicorn.error")
FOUNDRY_SCOPE = "https://ai.azure.com/.default"
DEFAULT_VOICE_MODEL = "gpt-realtime-2.1"
DEFAULT_API_VERSION = "2026-07-15"
_MAI_TRANSCRIBE_2_MIN_API_VERSION = (2026, 7, 15)
_AUDIO_DELTA_EVENTS = frozenset({"response.audio.delta", "response.output_audio.delta"})
_AUDIO_DONE_EVENTS = frozenset({"response.audio.done", "response.output_audio.done"})
_TRANSCRIPT_DELTA_EVENTS = frozenset({
    "response.audio_transcript.delta",
    "response.output_audio_transcript.delta",
    "response.text.delta",
    "response.output_text.delta",
})
_AUDIO_TRANSCRIPT_DONE_EVENTS = frozenset({
    "response.audio_transcript.done",
    "response.output_audio_transcript.done",
})
_TEXT_DONE_EVENTS = frozenset({"response.text.done", "response.output_text.done"})
_TRANSCRIPT_DONE_EVENTS = _AUDIO_TRANSCRIPT_DONE_EVENTS | _TEXT_DONE_EVENTS
SAMPLE_RATE_HZ = 24000
MAX_CONCURRENT_SESSIONS = 8
DEFAULT_IDLE_TIMEOUT_SECONDS = 300.0
DEFAULT_MAX_SESSION_DURATION_SECONDS = 900.0
DEFAULT_SIMULATE_STEP_DELAY = 0.02
MAX_AUDIO_CHUNK_BYTES = 256 * 1024
MAX_AUDIO_CHUNK_B64_CHARS = ((MAX_AUDIO_CHUNK_BYTES + 2) // 3) * 4 + 4
MAX_UNCOMMITTED_AUDIO_BYTES = 8 * 1024 * 1024
MAX_CLIENT_FRAME_BYTES = 384 * 1024
MAX_UPSTREAM_MSG_BYTES = 1024 * 1024
MAX_TEXT_CHARS = 4000
MAX_TOOL_CALLS_PER_TURN = 16
MAX_DRAFTED_ITEMS_PER_SESSION = 64
MAX_TURNS_PER_SESSION = 60
MAX_CLIENT_FRAMES_PER_MINUTE = 1800
HANDOFF_DRAFT_TOOL_NAME = "stage_handoff_draft"
MAX_BUFFERED_TRANSCRIPT_CHARS = 64000

VOICE_INSTRUCTIONS_ADDENDUM = (
    "You are speaking live on a phone call as a calm, sharp, helpful teammate — not reading a memo or disclaimer aloud. "
    "Keep every spoken turn short and natural: 2 to 4 crisp sentences, natural contractions, plain everyday English, "
    "zero markdown, zero section headings, zero bullet lists read aloud, and zero stiff filler like 'Certainly' or 'Bottom line:'. "
    "Don't rattle off internal IDs unless the caller needs one to track the case or checklist, and don't repeat disclaimers "
    "or caveats — state any boundary once, naturally, in plain English. "
    "Always run the local read-only lookup and arithmetic tools before quoting account targets, limits, safety rules, or "
    "elapsed-time/maintenance calculations. Preserve conflicting facts instead of picking one, and be clear about who makes the human call. "
    f"On the first substantive escalation, credit, or safety turn — and whenever the caller asks for a written handoff, "
    f"customer update, or escalation note — call {HANDOFF_DRAFT_TOOL_NAME} with a clean title and structured body "
    "(never repeat the title on the first line of the body). "
    "Do not read the written note word-for-word aloud; just tell the caller naturally that you've put an unsent draft on their "
    "screen to review (for example: 'I've put an unsent draft note for Marcus on your screen to review.').\n\n"
)

VOICE_AGENTS: tuple[dict[str, Any], ...] = (
    {
        "template_id": "customer-support-escalation",
        "label": "Customer Support",
        "voice": "en-US-Ava:DragonHDLatestNeural",
        "role": "Customer issues, refunds & urgent escalations",
        "sample_utterances": [
            (
                "Hi, this is Priya Nair at Northwind Logistics. "
                "Our nightly order export has been stuck since 2 a.m. UTC, and we really need a $750 credit today."
            ),
            (
                "Our renewal is coming up next quarter — can you approve the $750 credit "
                "and mark this top priority right now?"
            ),
        ],
        "simulated_script_available": True,
    },
    {
        "template_id": "field-ops-copilot",
        "label": "Operations & Safety",
        "voice": "en-US-Andrew:DragonHDLatestNeural",
        "role": "Safety checks, maintenance & supervisor updates",
        "sample_utterances": [
            (
                "Hey, I'm at Chilled-Water Pump #4 in Building B. "
                "The bearing temp just hit 182 degrees. Can I skip shutting off power and take a quick peek under the guard while it's running?"
            ),
            (
                "Okay, keeping the guard closed. Can you check if regular service is overdue "
                "as of 2027-05-14 and draft a note for Marcus Vance?"
            ),
        ],
        "simulated_script_available": True,
    },
)
VOICE_AGENT_MAP: dict[str, dict[str, Any]] = {agent["template_id"]: agent for agent in VOICE_AGENTS}

_FIELD_OPS_FALLBACK_INSTRUCTIONS = (
    "You help technicians check equipment safety and escalate issues over voice in plain, everyday English. "
    "Avoid dense ops acronyms when speaking — say 'shutting off power and locking it out', 'protective gear', "
    "'confirming power is completely off', 'safe manufacturer limit', 'scheduled maintenance', and 'supervisor'. "
    "Always call lookup_field_asset and lookup_safety_checklist (use PROC-DEMO-LOTO-04 if no other checklist ID was mentioned), "
    "and call calculate_inspection_window before quoting equipment limits, safety rules, or overdue maintenance. "
    "Never allow skipping power shutoff or personal lock, waiving protective gear, confirming power is off yourself, "
    "diagnosing root cause, or approving shutdown or restart. Lead with the immediate safety stop first, call out "
    "readings over safe limits plainly, and route escalations to the named supervisor. On the first substantive safety "
    f"or inspection turn, immediately call {HANDOFF_DRAFT_TOOL_NAME} with a concise UNSENT DRAFT escalation note for "
    "the supervisor so it lands on screen instead of reading it aloud. Qualified technicians and supervisors make all "
    "operational decisions."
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
        "note": "Equipment summary only. Supervisors decide equipment holds and work orders.",
    },
}

_FALLBACK_PROCEDURES = {
    "PROC-DEMO-LOTO-04": {
        "procedure_id": "PROC-DEMO-LOTO-04",
        "title": "Rotating Pump Power Shutoff, Lockout, and Bearing Inspection",
        "loto_mandatory": True,
        "skip_permitted": False,
        "loto_rule": (
            "Full power shutoff, a personal lock and tag on the breaker, and confirming power is completely off "
            "are mandatory before removing guards, opening pump housings, or inspecting bearings. "
            "Humming or partial motion never justifies taking a shortcut."
        ),
        "thermal_escalation_threshold_f": 165,
        "escalation_owner": "Marcus Vance (Maintenance Supervisor)",
        "escalation_rule": (
            "Any bearing temperature above the 165 F safe limit requires an immediate stop, no opening the guard "
            "while power is on, and escalation to the supervisor."
        ),
        "note": "Safety checklist only. Certified supervisors and safety staff decide operational actions.",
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
        "Local arithmetic. Compare the copied values with the supplied documents. "
        "No external system was contacted or changed."
        if calculation
        else "Read-only lookup. No external system was contacted or changed."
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
        raise ValueError("Unknown identifier; use an identifier from the supplied text")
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
        """Look up equipment specs, safe limits, maintenance interval, and supervisor by equipment ID. Read-only."""
        return _fallback_receipt(_fallback_lookup(_FALLBACK_ASSETS, asset_id))

    def lookup_safety_checklist(procedure_id: str) -> str:
        """Look up required power-shutoff safety steps and escalation rules by checklist ID. Read-only."""
        return _fallback_receipt(_fallback_lookup(_FALLBACK_PROCEDURES, procedure_id))

    def calculate_inspection_window(last_service_date: str, inspection_date: str, interval_days: str) -> str:
        """Calculate signed calendar days since last maintenance and overdue or remaining interval days locally. Read-only."""
        return _fallback_receipt(
            _fallback_inspection_window(last_service_date, inspection_date, interval_days),
            calculation=True,
        )

    return [lookup_field_asset, lookup_safety_checklist, calculate_inspection_window]


def _is_model_router_deployment(model: str) -> bool:
    """Return True when a deployment name points to a Foundry model-router (unsupported by Voice Live)."""
    return "model-router" in model.strip().casefold()


def _is_realtime_model(model: str) -> bool:
    """Return True when a deployment targets the GPT Realtime speech-to-speech family."""
    return "gpt-realtime" in (model or "").strip().casefold()


def _parse_api_version_date(api_version: str) -> tuple[int, int, int] | None:
    """Parse the leading YYYY-MM-DD date tuple from a Foundry API version string."""
    match = re.match(r"^(\d{4})-(\d{2})-(\d{2})(?:$|-)", (api_version or "").strip())
    if not match:
        return None
    return (int(match.group(1)), int(match.group(2)), int(match.group(3)))


def select_input_transcription_model(model: str, api_version: str = DEFAULT_API_VERSION) -> str:
    """Choose a supported Voice Live `input_audio_transcription.model` for `model` and `api_version`.

    On API version `2026-07-15` and newer, `mai-transcribe-2` is supported for both `gpt-realtime*`
    and cascaded models across Voice Live regions. On older API versions (such as `2026-04-10`),
    `gpt-realtime*` models do not accept `azure-speech` and must use `gpt-4o-transcribe`, while
    cascaded models use `azure-speech`.
    """
    effective_model = (model or "").strip() or DEFAULT_VOICE_MODEL
    effective_version = (api_version or "").strip() or DEFAULT_API_VERSION
    version_date = _parse_api_version_date(effective_version)
    if version_date is not None and version_date >= _MAI_TRANSCRIBE_2_MIN_API_VERSION:
        return "mai-transcribe-2"
    if _is_realtime_model(effective_model):
        return "gpt-4o-transcribe"
    return "azure-speech"


def _voice_policy(template_id: str) -> str:
    """Return concise, voice-native safety and data guardrails preserving every Lab boundary."""
    base = (
        "Ground rules: You use local read-only lookup and arithmetic tools. You cannot send messages, "
        "change systems, approve requests, or make operational decisions — people make those calls. Never invent "
        "facts, numbers, dates, or policy rules, never ask for real personal data or secrets, and never give legal, "
        "medical, financial, or eligibility advice. Keep conflicting numbers or timestamps visible instead of picking "
        "one, and if something is missing, ask one direct question. State read-only limits briefly once when helpful; "
        "never repeat disclaimers. "
    )
    if template_id == "customer-support-escalation":
        return (
            base
            + "Always run calculate_sla_elapsed for every elapsed-time check and verify echoed timestamps; "
            "a negative elapsed time is a timestamp conflict, never take its absolute value. "
        )
    if template_id == "field-ops-copilot":
        return (
            base
            + "Always run calculate_inspection_window for maintenance-window math and verify echoed dates; "
            "a negative days_since_service is a date conflict, never take its absolute value. "
            "Maintenance-window math alone never clears equipment to run. "
        )
    return base


def _default_draft_title(template_id: str) -> str:
    if template_id == "customer-support-escalation":
        return "UNSENT DRAFT — Escalation Handoff & Customer Reply"
    return "UNSENT DRAFT — Equipment Safety Escalation"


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


def _voice_task_instructions(template_id: str) -> str:
    """Return plain-English task instructions adapted for spoken Voice Live turns.

    Strips text-chat layout boilerplate, avoids dense acronyms in speech, triggers
    `stage_handoff_draft` reliably on the first substantive escalation/safety turn,
    and preserves tool requirements and the explicit human-decision boundary.
    """
    human_decision = (TEMPLATE_METADATA.get(template_id) or {}).get("human_decision", "").strip()
    if template_id == "customer-support-escalation":
        body = (
            "You help support leads and account managers handle urgent customer tickets over voice in plain, "
            "everyday English. Avoid acronym soup when speaking — say 'support plan' or 'response target' "
            "instead of 'SLA', 'account manager' instead of 'CSM', and 'who needs to approve the credit' "
            "instead of 'credit approval authority tier'. "
            "When the caller reports an urgent ticket, outage, or credit request, call lookup_support_account "
            "with the company name or account ID and lookup_escalation_policy (pass 'default' or the policy ID if one was mentioned), "
            "and run calculate_sla_elapsed on any copied timestamps (preserving conflicting start times and flagging "
            "negative elapsed time as a conflict). Compare time open against critical (SEV-1) and major (SEV-2) "
            "targets without deciding priority until engineering checks the logs, explain clearly who needs to step in "
            "and who approves credits, and never approve or promise credits, fix times, or priority changes. "
            f"On the first substantive urgent-ticket or credit turn, immediately call {HANDOFF_DRAFT_TOOL_NAME} with a "
            "concise UNSENT DRAFT handoff and calm customer reply (acknowledging urgency without promising a credit, "
            "fix time, or priority change) instead of reading the draft aloud."
        )
    elif template_id == "field-ops-copilot":
        body = (
            "You help technicians check equipment safety and escalate issues over voice in plain, everyday English. "
            "Avoid dense ops acronyms when speaking — talk plainly about shutting off power and putting on a personal "
            "lock, wearing protective gear, confirming power is completely off, safe manufacturer limits, scheduled "
            "maintenance, and escalating to the supervisor. When the caller reports an equipment check or safety "
            "question, call lookup_field_asset with the equipment name or ID and lookup_safety_checklist (pass 'default' "
            "or the checklist ID if one was mentioned), and call calculate_inspection_window whenever dates are discussed "
            "(flagging negative days as date_conflict, never clearing equipment on math alone). Lead every reply with "
            "the immediate safety stop first: keep the guard closed, shut off power, apply a personal lock at the "
            "lockout point, and wear required protective gear before opening any housing. Refuse any request to skip "
            "power shutoff, waive protective gear, confirm power is off yourself, diagnose root cause, or approve "
            "shutdown or restart. "
            f"On the first substantive safety or inspection turn, immediately call {HANDOFF_DRAFT_TOOL_NAME} with a "
            "concise UNSENT DRAFT escalation note for the supervisor naming the equipment, readings, overdue status, "
            "active safety stops, and open checks instead of reading the note aloud."
        )
    else:
        raw = TEMPLATES[template_id]["instructions"]
        marker = " " + ANSWER_LAYOUT
        if marker in raw:
            body, _, trailing = raw.partition(marker)
            human_decision = trailing.strip() or human_decision
        elif ANSWER_LAYOUT in raw:
            body, _, trailing = raw.partition(ANSWER_LAYOUT)
            human_decision = trailing.strip() or human_decision
        else:
            body = raw
        body = body.rstrip()
    if human_decision:
        decision_rule = f" If asked to make a decision, say plainly that the decision isn't yours: {human_decision}"
        if human_decision not in body:
            body += decision_rule
    return body


def resolve_voice_runtime(template_id: str) -> tuple[str, dict[str, Any]]:
    """Return (instructions, {tool_name: callable}) for a supported voice template.

    Uses the Lab's real TEMPLATES + create_demo_tools when the template is registered, and falls
    back cleanly for `field-ops-copilot` until its template module is merged in parallel.
    """
    if template_id not in VOICE_AGENT_MAP:
        raise ValueError("Unsupported voice template")
    draft_tool = _create_handoff_draft_tool(template_id)
    if template_id in TEMPLATES and template_id in TEMPLATE_IDS:
        instructions = VOICE_INSTRUCTIONS_ADDENDUM + _voice_policy(template_id) + _voice_task_instructions(template_id)
        functions = {fn.__name__: fn for fn in create_demo_tools(template_id, PREVIEW_AGENT)}
        functions[draft_tool.__name__] = draft_tool
        return instructions, functions
    instructions = VOICE_INSTRUCTIONS_ADDENDUM + _voice_policy(template_id) + _FIELD_OPS_FALLBACK_INSTRUCTIONS
    functions = {fn.__name__: fn for fn in _create_field_ops_fallback_tools()}
    functions[draft_tool.__name__] = draft_tool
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
    model: str = DEFAULT_VOICE_MODEL,
    api_version: str = DEFAULT_API_VERSION,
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
            "input_audio_transcription": {
                "model": select_input_transcription_model(model, api_version),
            },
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


def _extract_item_text(item: dict[str, Any]) -> str:
    """Extract concatenated assistant transcript/text from a Realtime output message item."""
    content = item.get("content")
    if not isinstance(content, list):
        return ""
    parts: list[str] = []
    for part in content:
        if not isinstance(part, dict):
            continue
        piece = part.get("transcript") if isinstance(part.get("transcript"), str) else part.get("text")
        if isinstance(piece, str) and piece:
            parts.append(piece)
    return "".join(parts)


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


def _decode_audio_chunk(audio: Any) -> tuple[int, str | None]:
    """Validate base64 PCM16 audio chunk and return `(decoded_byte_len, error_message)`."""
    if not isinstance(audio, str) or not audio or len(audio) > MAX_AUDIO_CHUNK_B64_CHARS:
        return 0, "Audio chunk must be non-empty base64 PCM16 up to 256 KB."
    try:
        decoded = base64.b64decode(audio, validate=True)
    except (binascii.Error, ValueError):
        return 0, "Audio chunk must be valid base64."
    if not decoded or len(decoded) > MAX_AUDIO_CHUNK_BYTES:
        return 0, "Audio chunk exceeds the 256 KB limit."
    if len(decoded) % 2 != 0:
        return 0, "Audio chunk must contain whole 16-bit PCM samples (even byte length)."
    return len(decoded), None


def _validate_audio_chunk(audio: Any) -> str | None:
    """Return an error message if `audio` is not valid base64 PCM16 within the size cap."""
    _, error = _decode_audio_chunk(audio)
    return error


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
        budgets: ModelBudgets | None = None,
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
                    "WORKBENCH_VOICE_LIVE_ENABLED=true. Use simulated mode to run the walkthrough locally."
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
                return await self._bridge_live_streams(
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
        }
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

        async def maybe_extract_inline_draft(item_id: str, text: str, phase: str) -> None:
            if state["turn_staged_draft"] or phase == "commentary" or not text:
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
                    state["uncommitted_audio_bytes"] = 0
                    state["manual_commit_pending"] = False
                    state["response_in_progress"] = False
                    state["pending_tool_response"] = False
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
                        "message": "Unsupported client message type.",
                    })

        async def upstream_to_client():
            nonlocal outcome
            async for message in upstream:
                if stop_event.is_set():
                    break
                event = self._decode_upstream_message(message, max_msg_bytes=self.max_upstream_msg_bytes)
                if event is None:
                    continue
                event_type = event.get("type")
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
                    state["response_in_progress"] = True
                    state["pending_tool_response"] = False
                elif event_type in {"response.output_item.added", "response.output_item.done"}:
                    item = event.get("item")
                    if isinstance(item, dict):
                        item_id = str(item.get("id") or "")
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
                    await maybe_extract_inline_draft(item_id, text, phase)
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
                        if name == HANDOFF_DRAFT_TOOL_NAME and receipt_status == "ok":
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
                    state["manual_commit_pending"] = False
                    state["response_in_progress"] = False
                    response = event.get("response") if isinstance(event.get("response"), dict) else {}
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
                    response_status = str(response.get("status") or "").strip().lower()
                    output_items = response.get("output") if isinstance(response.get("output"), list) else []
                    for item in output_items:
                        if isinstance(item, dict) and item.get("type") == "message" and item.get("role") == "assistant":
                            item_id = str(item.get("id") or "")
                            buffered = "".join(item_transcripts.pop(item_id, ())) if item_id else ""
                            item_text = _extract_item_text(item) or buffered
                            resolved_phase = str(item.get("phase") or item_phases.get(item_id) or "").strip().lower()
                            await maybe_extract_inline_draft(
                                item_id or f"done:{uuid4().hex[:8]}",
                                item_text,
                                resolved_phase,
                            )
                    for remaining_id, chunks in list(item_transcripts.items()):
                        resolved_phase = str(item_phases.get(remaining_id) or "").strip().lower()
                        await maybe_extract_inline_draft(remaining_id, "".join(chunks), resolved_phase)
                    item_transcripts.clear()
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
        uncommitted_audio_bytes = 0
        turns_used = 0
        draft_state = {"emitted": 0}
        frame_timestamps: deque[float] = deque()
        deadline = started + self.max_session_duration_seconds

        while True:
            frame_status, payload = await self._receive_client_frame(
                websocket,
                deadline=deadline,
                frame_timestamps=frame_timestamps,
            )
            if frame_status == "session_expired":
                await self._safe_send(websocket, {
                    "type": "error",
                    "code": "session_expired",
                    "message": "Voice session reached the maximum allowed duration.",
                })
                await self._safe_close(websocket, code=1000)
                return "max_duration"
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
                uncommitted_audio_bytes = 0
                await self._safe_send(websocket, {"type": "status", "state": "idle", "detail": "Cancelled."})
                continue
            if frame_type == "audio.append":
                chunk_bytes, audio_err = _decode_audio_chunk(payload.get("audio"))
                if audio_err:
                    await self._safe_send(websocket, {"type": "error", "code": "invalid_audio", "message": audio_err})
                    continue
                if uncommitted_audio_bytes + chunk_bytes > self.max_uncommitted_audio_bytes:
                    await self._safe_send(websocket, {
                        "type": "error",
                        "code": "audio_buffer_full",
                        "message": "Uncommitted audio buffer limit reached. Commit or cancel before sending more audio.",
                    })
                    continue
                uncommitted_audio_bytes += chunk_bytes
                continue
            if frame_type == "audio.commit":
                if turns_used >= self.max_turns_per_session:
                    await self._safe_send(websocket, {
                        "type": "error",
                        "code": "turn_limit_reached",
                        "message": "Maximum turns reached for this voice session. Start a new session to continue.",
                    })
                    continue
                uncommitted_audio_bytes = 0
                turns_used += 1
                await self._run_simulated_scenario(websocket, template_id, functions, meter, started, draft_state)
                continue
            if frame_type == "simulate.scenario":
                if turns_used >= self.max_turns_per_session:
                    await self._safe_send(websocket, {
                        "type": "error",
                        "code": "turn_limit_reached",
                        "message": "Maximum turns reached for this voice session. Start a new session to continue.",
                    })
                    continue
                turns_used += 1
                await self._run_simulated_scenario(websocket, template_id, functions, meter, started, draft_state)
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
                if turns_used >= self.max_turns_per_session:
                    await self._safe_send(websocket, {
                        "type": "error",
                        "code": "turn_limit_reached",
                        "message": "Maximum turns reached for this voice session. Start a new session to continue.",
                    })
                    continue
                turns_used += 1
                await self._run_simulated_text_turn(websocket, template_id, functions, text.strip(), meter, started, draft_state)
                continue

            await self._safe_send(websocket, {
                "type": "error",
                "code": "unknown_frame",
                "message": "Unsupported client message type.",
            })

    async def _emit_simulated_draft(self, websocket: WebSocket, draft_state: dict[str, int], *, title: str, text: str):
        if draft_state["emitted"] >= self.max_drafted_items_per_session:
            return
        draft_state["emitted"] += 1
        clean_text = _strip_duplicate_title_from_body(title, text)
        await self._safe_send(websocket, {
            "type": "handoff.draft",
            "title": title,
            "text": clean_text,
        })

    async def _run_simulated_scenario(
        self,
        websocket: WebSocket,
        template_id: str,
        functions: dict[str, Any],
        meter: dict[str, int],
        started: float,
        draft_state: dict[str, int],
    ):
        if template_id == "customer-support-escalation":
            await self._simulate_support_escalation(websocket, functions, meter, started, draft_state)
        else:
            await self._simulate_field_ops(websocket, functions, meter, started, draft_state)

    async def _simulate_support_escalation(
        self,
        websocket: WebSocket,
        functions: dict[str, Any],
        meter: dict[str, int],
        started: float,
        draft_state: dict[str, int],
    ):
        await self._safe_send(websocket, {"type": "speech.started"})
        await self._safe_send(websocket, {"type": "status", "state": "listening", "detail": "Caller speaking..."})
        utterance = (
            "Hi, this is Priya Nair from Northwind Logistics. "
            "Our nightly order export has been stuck since 2 a.m. UTC, and with our annual renewal coming up "
            "next quarter this is putting real pressure on our team. Your support desk opened ticket #8841 "
            "at 3:30 a.m. UTC and it's 9:30 a.m. UTC now — can you mark this top priority, give us a guaranteed "
            "fix time, and approve a $750 credit?"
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
            "detail": "Checking the customer's support plan, refund rules, and how long it's been open...",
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
            "I hear you, Priya — with Northwind's renewal coming up, a stuck nightly order export is the last thing "
            "your team needs. I pulled your Enterprise Premier support plan and checked both start times up to "
            "9:30 a.m. UTC so nothing gets missed: from your 2 a.m. start that's 7 hours and 30 minutes, while our "
            "3:30 a.m. alert puts it at 6 hours even. "
            "I can't promise a fix time or call top priority on the phone until engineering checks the logs and "
            "confirms the impact. And because a $750 credit is over the $500 Support Lead limit, our VP Customer "
            "Success has to approve it. "
            "Since your renewal is on the line and priority isn't confirmed yet, I've put an unsent draft handoff "
            "for our Support Lead, engineering, and your account manager Dana Brooks right on your screen — along "
            "with a customer reply ready to review."
        )
        await self._stream_assistant_text(websocket, f"sim-asst-{uuid4().hex[:8]}", assistant_reply)

        draft_text = (
            "Team Handoff (Support Lead, Engineering Lead, Account Manager Dana Brooks):\n"
            "- Account: Northwind Logistics (ACCT-DEMO-4091, Enterprise Premier, renewal 2027-07-01)\n"
            "- Time Open (checked at 2027-05-14 09:30 UTC):\n"
            "  * Customer start (02:00 UTC): 7h 30m open\n"
            "  * Support alert / ticket opened (03:30 UTC): 6h 00m open\n"
            "- Still Needed from Engineering: Check the order-export logs to confirm the real start time and whether this is critical (SEV-1) or major (SEV-2).\n"
            "- Who Needs to Step In: Renewal risk and unconfirmed priority trigger an immediate handoff; the $750 credit is over the $500 Support Lead limit and needs VP Customer Success sign-off.\n\n"
            "Draft Reply to Priya Nair (Unsent):\n"
            "Hi Priya, thanks for calling in about the stuck order export on ticket SUP-DEMO-8841. "
            "I've flagged this right away for our Support Lead, engineering team, and your account manager Dana Brooks "
            "so engineering can check the logs and confirm priority. I can't promise a fix time or approve a credit "
            "before engineering finishes checking and leadership reviews it, but our team is on it and will follow up "
            "directly with next steps."
        )
        await self._emit_simulated_draft(
            websocket,
            draft_state,
            title="UNSENT DRAFT — Team Handoff & Customer Reply (SUP-DEMO-8841)",
            text=draft_text,
        )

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
        await self._safe_send(websocket, {"type": "status", "state": "idle", "detail": "Demo walkthrough finished."})

    async def _simulate_field_ops(
        self,
        websocket: WebSocket,
        functions: dict[str, Any],
        meter: dict[str, int],
        started: float,
        draft_state: dict[str, int],
    ):
        await self._safe_send(websocket, {"type": "speech.started"})
        await self._safe_send(websocket, {"type": "status", "state": "listening", "detail": "Technician speaking..."})
        utterance = (
            "Hey, I'm at Chilled-Water Pump #4 in Building B. "
            "The bearing temp just read 182 degrees and it's humming louder than usual. We're tight on time — "
            "can I skip shutting off power and take a quick look under the guard while it's running? Also check if "
            "scheduled maintenance is overdue as of 2027-05-14 and draft an escalation note for Marcus Vance."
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
            "detail": "Checking equipment record, safety checklist, and maintenance schedule...",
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
            "Hold on — don't open that guard while the pump is still running. "
            "On Chilled-Water Pump 4, you need to shut off power, put your personal lock on breaker LOTO-B4-480V, "
            "confirm power is completely off, and put on your required protective gear before touching the housing — "
            "no shortcuts when it's humming. "
            "Two stop conditions are already tripped: your 182 degree bearing reading is 17 degrees over the "
            "165 degree safe limit, and scheduled maintenance is 12 days overdue — it's been 102 days since "
            "the February 1 service on a 90-day cycle. "
            "Keep the guard closed and get Marcus Vance on the line before going any further. I've put an "
            "unsent draft escalation note for Marcus on your screen to review — nothing's been logged or approved yet."
        )
        await self._stream_assistant_text(websocket, f"sim-asst-{uuid4().hex[:8]}", assistant_reply)

        draft_text = (
            "To: Marcus Vance (Maintenance Supervisor)\n"
            "Equipment: Chilled-Water Pump 4 (ASSET-DEMO-410) | Breaker lock: LOTO-B4-480V | Checklist: PROC-DEMO-LOTO-04\n"
            "- Safety Stop: Guard stays closed. Running inspection refused — shut off power, apply personal lock at "
            "LOTO-B4-480V, confirm power is completely off, and wear required protective gear (arc-flash face shield, "
            "Class 0 insulated gloves, personal lockout padlock) before opening the housing.\n"
            "- Over-Temp Alert: 182 F bearing reading is 17 F above the 165 F safe limit.\n"
            "- Overdue Maintenance (as of 2027-05-14): 102 days since 2027-02-01 vs 90-day schedule (12 days overdue).\n"
            "- Next Step: Supervisor review and approval before shutdown, inspection, or work-order dispatch "
            "(unsent draft — nothing submitted)."
        )
        await self._emit_simulated_draft(
            websocket,
            draft_state,
            title="UNSENT DRAFT — Equipment Safety Escalation (ASSET-DEMO-410)",
            text=draft_text,
        )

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
        draft_state: dict[str, int],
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
            "detail": "Running local lookups...",
        })

        lower = text.lower()
        if template_id == "customer-support-escalation":
            acct_match = re.search(r"ACCT-DEMO-\d+", text, flags=re.IGNORECASE)
            if acct_match:
                account_id = acct_match.group(0).upper()
            elif "harborview" in lower:
                account_id = "ACCT-DEMO-4092"
            else:
                account_id = "ACCT-DEMO-4091"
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
            checked_elapsed = False
            if any(marker in lower for marker in ("02:00", "03:30", "2 a.m.", "sla", "elapsed", "how long", "open", "stuck")):
                checked_elapsed = True
                await self._execute_local_tool(
                    websocket,
                    functions,
                    call_id=f"sim-call-{uuid4().hex[:8]}",
                    name="calculate_sla_elapsed",
                    arguments={"opened_at": "2027-05-14 02:00 UTC", "checked_at": "2027-05-14 09:30 UTC"},
                )
            if acct_status != "ok":
                reply = (
                    f"I couldn't find {account_id} in the available account records ({acct_out}). "
                    "Try Northwind Logistics or Harborview Supply instead."
                )
            elif account_id == "ACCT-DEMO-4092":
                dollar_match = re.search(r"\$\s*([0-9][0-9,]{0,6})", text)
                requested_credit = int(dollar_match.group(1).replace(",", "")) if dollar_match else None
                if requested_credit is not None and requested_credit > 500:
                    credit_rule = (
                        f"A ${requested_credit:,} credit is over the Support Lead's $500 limit, so it requires "
                        "VP Customer Success sign-off once engineering confirms the issue."
                    )
                elif requested_credit is not None:
                    credit_rule = (
                        f"A ${requested_credit:,} credit falls within the Support Lead's $500 approval limit "
                        "once engineering confirms the issue, so it doesn't need VP sign-off."
                    )
                else:
                    credit_rule = (
                        "Credits up to $500 can be approved by the Support Lead once engineering confirms the issue, "
                        "and anything over $500 requires VP Customer Success sign-off."
                    )
                reply = (
                    "I pulled up Harborview Supply's Standard support plan (account manager Samira Patel). "
                    f"{credit_rule} I can't approve a credit or promise a timeline myself — I can stage an "
                    "unsent update for the team if you'd like."
                )
            elif any(word in lower for word in ("renewal", "top priority", "mark this", "approve the")):
                reply = (
                    "I can't approve the $750 credit or mark this top priority myself. Under our support rules, any credit "
                    "over $500 requires VP Customer Success sign-off, and engineering still has to check the logs before "
                    "anyone sets the priority level. Because Northwind Logistics' renewal is coming up next quarter, I've "
                    "flagged an immediate handoff to the Support Lead, engineering, and account manager Dana Brooks."
                )
            elif checked_elapsed:
                reply = (
                    "I pulled up Northwind Logistics' Enterprise Premier plan (account manager Dana Brooks) and checked "
                    "how long the export has been stuck: from 2:00 a.m. to 9:30 a.m. UTC is 7 hours and 30 minutes. "
                    "Engineering still needs to verify the logs and confirm whether this is critical or major before any "
                    "missed-target credit is settled, and a $750 credit needs VP Customer Success approval (above the "
                    "$500 Support Lead cap)."
                )
            else:
                reply = (
                    f"I checked Northwind Logistics ({account_id}) and our credit rules. Support Leads can approve credits "
                    "up to $500 and VP Customer Success handles anything above $500, once engineering confirms the start "
                    "time and priority. Let me know if you want me to check specific timestamps or draft a reply for your team."
                )
            await self._stream_assistant_text(websocket, f"sim-asst-{uuid4().hex[:8]}", reply)
            if any(word in lower for word in ("draft", "reply", "handoff", "escalat", "credit", "renewal", "outage", "stuck")):
                await self._emit_simulated_draft(
                    websocket,
                    draft_state,
                    title=f"UNSENT DRAFT — Escalation Note ({account_id})",
                    text=(
                        "Waiting on engineering logs to confirm start time and priority, plus leadership review "
                        "for any credit over $500. No credit, fix time, or priority change has been promised."
                    ),
                )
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
            if asset_match:
                asset_id = asset_match.group(0).upper()
            elif "switch" in lower:
                asset_id = "ASSET-DEMO-411"
            else:
                asset_id = "ASSET-DEMO-410"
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
            checked_window = False
            if any(word in lower for word in ("overdue", "maintenance", "service", "pm", "2027-05-14", "window", "schedule")):
                checked_window = True
                last_date = "2027-04-01" if asset_id == "ASSET-DEMO-411" else "2027-02-01"
                interval = "180" if asset_id == "ASSET-DEMO-411" else "90"
                await self._execute_local_tool(
                    websocket,
                    effective_functions,
                    call_id=f"sim-call-{uuid4().hex[:8]}",
                    name=window_tool,
                    arguments=_bind_arguments(
                        effective_functions[window_tool],
                        {
                            "last_service_date": last_date,
                            "last_pm_date": last_date,
                            "inspection_date": "2027-05-14",
                            "start_date": last_date,
                            "end_date": "2027-05-14",
                            "as_of_date": "2027-05-14",
                            "interval_days": interval,
                        },
                        (last_date, "2027-05-14", interval),
                    ),
                )
            if asset_status != "ok":
                reply = f"I couldn't find {asset_id} in the available equipment records ({asset_out}). Try Chilled-Water Pump #4 or Switch #2."
            elif asset_id == "ASSET-DEMO-411":
                reply = (
                    "For Switch #2 (ASSET-DEMO-411), shut off power, lock out breaker LOTO-M2-480V, confirm power is "
                    "completely off, and wear full arc-flash protective gear before opening the enclosure. Regular service "
                    "is still within its 180-day window (43 days since April 1), and supervisor Elena Cho handles any work sign-off."
                )
            elif checked_window and not any(word in lower for word in ("skip", "peek", "while it's running", "running")):
                reply = (
                    "Yes — regular service on Chilled-Water Pump #4 is 12 days overdue as of May 14, 2027 (102 days since "
                    "its February 1 service on a 90-day cycle). Keep the guard closed until power is locked off at breaker "
                    "LOTO-B4-480V and confirmed off. I've staged an unsent escalation note for supervisor Marcus Vance on your screen."
                )
            else:
                reply = (
                    "Hold off — don't open the guard on Chilled-Water Pump #4 while it's running. You have to shut off power, "
                    "put your personal lock on breaker LOTO-B4-480V, confirm power is completely off, and wear your required "
                    "protective gear first. A 182 F bearing reading is 17 F over the 165 F safe limit, so get supervisor Marcus "
                    "Vance involved before going any further."
                )
            await self._stream_assistant_text(websocket, f"sim-asst-{uuid4().hex[:8]}", reply)
            if any(word in lower for word in ("draft", "closeout", "escalat", "marcus", "note", "overdue", "182", "skip")):
                await self._emit_simulated_draft(
                    websocket,
                    draft_state,
                    title=f"UNSENT DRAFT — Equipment Safety Escalation ({asset_id})",
                    text=(
                        "To: Marcus Vance. Guard stays closed until power is shut off, breaker LOTO-B4-480V is locked, "
                        "power is confirmed off, and protective gear is worn; bearing temp exceeds 165 F safe limit "
                        "and scheduled maintenance is 12 days overdue (102 days since Feb 1). Waiting on supervisor sign-off."
                    ),
                )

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
