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
from typing import Any
from urllib.parse import urlencode, urlparse
from uuid import uuid4

from fastapi import WebSocket, WebSocketDisconnect

from agent_runtime.demo_tools import TEMPLATE_IDS, create_demo_tools, create_knowledge_tools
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
INTERRUPTED_DETAIL = "Interrupted — ready for your next turn"

VOICE_INSTRUCTIONS_ADDENDUM = (
    "You are speaking live on a phone call as a calm, sharp, helpful teammate — not reading a memo or disclaimer aloud. "
    "Keep every spoken turn short and natural: 2 to 4 crisp sentences, natural contractions, plain everyday English, "
    "zero markdown, zero section headings, zero bullet lists read aloud, and zero stiff filler like 'Certainly' or 'Bottom line:'. "
    "Don't rattle off internal IDs unless the caller needs one to track the case or request, and don't repeat disclaimers "
    "or caveats — state any boundary once, naturally, in plain English. "
    "Always run the local read-only lookup and arithmetic tools before quoting account targets, limits, catalog prices, "
    "purchasing rules, or elapsed-time/quote calculations. Preserve conflicting facts instead of picking one, and be clear about who makes the human call. "
    f"On the first substantive escalation, credit, or purchase-request turn — and whenever the caller asks for a written handoff, "
    f"customer update, or purchase summary — call {HANDOFF_DRAFT_TOOL_NAME} with a clean title and structured body "
    "(never repeat the title on the first line of the body). "
    "Do not read the written note word-for-word aloud; just tell the caller naturally that you've put an unsent draft on their "
    "screen to review (for example: 'I've put an unsent draft purchase request on your screen to review.').\n\n"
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
        "template_id": "purchasing-order-assistant",
        "label": "Purchasing & Orders",
        "voice": "en-US-Andrew:DragonHDLatestNeural",
        "role": "Catalog prices, budgets, bulk quotes & purchase rules",
        "sample_utterances": [
            (
                "Hey, we need to order 45 Ergonomic Office Chairs for our Facilities team under our $8,500 Q2 budget. "
                "We only have 1 quote so far — can we split this into two smaller orders of 20 and 25 chairs to skip the 3-quote bid rule?"
            ),
            (
                "Got it, no splitting orders. What if we scale down to 25 chairs instead, "
                "and can you draft a purchase request for our department lead?"
            ),
        ],
        "simulated_script_available": True,
    },
)
VOICE_AGENT_MAP: dict[str, dict[str, Any]] = {agent["template_id"]: agent for agent in VOICE_AGENTS}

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
    if template_id == "purchasing-order-assistant":
        return (
            base
            + "Always run calculate_order_quote for order totals, discounts, shipping, tax, budgets, and "
            "approval thresholds, and verify every echoed number. Never invent a tax rate or assume tax-exempt "
            "status, never allow splitting one need into multiple orders to dodge a threshold, and never place "
            "an order, issue a PO, or waive required quotes. "
        )
    return base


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
    elif template_id == "purchasing-order-assistant":
        body = (
            "You help public-sector and private-sector teams check catalog prices, bulk discounts, department "
            "budgets, and purchasing rules over voice in plain, everyday English. Avoid procurement jargon when "
            "speaking — talk plainly about list price, bulk discount, shipping, sales tax or tax-exempt status, "
            "department budget, required quotes, and who needs to sign off. When the caller asks about an order "
            "or purchase request, call lookup_catalog_item with the item name or catalog ID, lookup_purchasing_policy "
            "(pass 'default' or the policy ID if mentioned), and calculate_order_quote with the itemized quantities, "
            "discounts, shipping, budget, quotes received, and any split-order request before quoting totals or rules. "
            "Never invent a tax rate or assume tax-exempt status. Firmly refuse any request to split one order into "
            "smaller orders to skip an approval or quote threshold, waive quotes, use an unapproved vendor, or place "
            "an order or PO. Lead with the exact total, budget impact, and any policy blocker first. "
            f"On the first substantive purchase or quote turn, immediately call {HANDOFF_DRAFT_TOOL_NAME} with a "
            "concise UNSENT DRAFT purchase request summary naming the item ID, itemized total, budget impact, "
            "approval tier, missing quotes, and open questions instead of reading the draft aloud."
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


def resolve_voice_runtime(template_id: str, *, mcp_plane=None) -> tuple[str, dict[str, Any]]:
    """Return (instructions, {tool_name: callable}) for a supported voice template via the unified MCP tool plane."""
    if template_id not in VOICE_AGENT_MAP:
        raise ValueError("Unsupported voice template")
    if template_id not in TEMPLATES or template_id not in TEMPLATE_IDS:
        raise ValueError("Voice template is not registered")
    draft_tool = _create_handoff_draft_tool(template_id)
    instructions = VOICE_INSTRUCTIONS_ADDENDUM + _voice_policy(template_id) + _voice_task_instructions(template_id)
    if mcp_plane is not None:
        functions = mcp_plane.functions_for_template(
            template_id, PREVIEW_AGENT, extra_functions={draft_tool.__name__: draft_tool},
        )
    else:
        functions = {
            fn.__name__: fn
            for fn in [*create_demo_tools(template_id, PREVIEW_AGENT), *create_knowledge_tools(template_id, PREVIEW_AGENT)]
        }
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


class _SimulatedTurnRunner:
    """Runs one simulated turn at a time as a cancellable task so Interrupt takes effect immediately."""

    def __init__(self, service: "VoiceLiveService", websocket: WebSocket, session_id: str, template_id: str):
        self._service = service
        self._websocket = websocket
        self._session_id = session_id
        self._template_id = template_id
        self._task: asyncio.Task | None = None

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    def start(self, turn: Any) -> None:
        self._task = asyncio.create_task(self._guard(turn))

    async def stop(self) -> bool:
        """Cancel the running turn and wait until it has emitted its final event."""
        if not self.running:
            return False
        task = self._task
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        return True

    async def reject_if_busy(self) -> bool:
        if not self.running:
            return False
        await self._service._safe_send(self._websocket, {
            "type": "error",
            "code": "turn_in_progress",
            "message": "A turn is still running. Wait for it to finish or interrupt it first.",
        })
        return True

    async def _guard(self, turn: Any) -> None:
        try:
            await turn
        except asyncio.CancelledError:
            raise
        except Exception as problem:
            LOGGER.warning(json.dumps({
                "event": "workbench_voice_simulated_turn_failed",
                "session_id": self._session_id,
                "template_id": self._template_id,
                "error_type": type(problem).__name__,
            }))
            await self._service._safe_send(self._websocket, {
                "type": "error",
                "code": "turn_failed",
                "message": "The simulated turn could not be completed.",
            })
            await self._service._safe_send(self._websocket, {"type": "status", "state": "idle", "detail": "Ready."})


class VoiceLiveService:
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
            "interrupted": False,
        }
        # Events that belong to a response the user has cancelled are dropped until the next response starts.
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
            nonlocal outcome
            async for message in upstream:
                if stop_event.is_set():
                    break
                event = self._decode_upstream_message(message, max_msg_bytes=self.max_upstream_msg_bytes)
                if event is None:
                    continue
                event_type = event.get("type")
                if state["interrupted"] and event_type in late_event_types:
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
                    state["response_in_progress"] = True
                    state["pending_tool_response"] = False
                    state["interrupted"] = False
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
        sent_chars = 0
        try:
            for index in range(0, len(words), chunk_size):
                piece = " ".join(words[index : index + chunk_size])
                if index + chunk_size < len(words):
                    piece += " "
                await self._safe_send(websocket, {
                    "type": "transcript.assistant.delta",
                    "item_id": item_id,
                    "delta": piece,
                })
                sent_chars += len(piece)
                if self.simulate_step_delay > 0:
                    await asyncio.sleep(self.simulate_step_delay)
        except asyncio.CancelledError:
            # Finalize the partial transcript so the UI does not leave a streaming entry behind.
            if sent_chars:
                await self._safe_send(websocket, {
                    "type": "transcript.assistant.done",
                    "item_id": item_id,
                    "text": text[:sent_chars],
                })
            raise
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
        _, functions = resolve_voice_runtime(template_id, mcp_plane=self.mcp_plane)
        turns = _SimulatedTurnRunner(self, websocket, session_id, template_id)
        try:
            return await self._simulated_session_loop(websocket, template_id, functions, started, turns)
        finally:
            await turns.stop()

    async def _simulated_session_loop(
        self,
        websocket: WebSocket,
        template_id: str,
        functions: dict[str, Any],
        started: float,
        turns: "_SimulatedTurnRunner",
    ) -> str:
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
                await turns.stop()
                await self._safe_send(websocket, {
                    "type": "error",
                    "code": "session_expired",
                    "message": "Voice session reached the maximum allowed duration.",
                })
                await self._safe_close(websocket, code=1000)
                return "max_duration"
            if frame_status == "timeout":
                if turns.running:
                    continue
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
                await turns.stop()
                await self._safe_close(websocket, code=1000)
                return "closed"
            if frame_type == "response.cancel":
                uncommitted_audio_bytes = 0
                await turns.stop()
                await self._safe_send(websocket, {"type": "status", "state": "listening", "detail": INTERRUPTED_DETAIL})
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
                if await turns.reject_if_busy():
                    continue
                if turns_used >= self.max_turns_per_session:
                    await self._safe_send(websocket, {
                        "type": "error",
                        "code": "turn_limit_reached",
                        "message": "Maximum turns reached for this voice session. Start a new session to continue.",
                    })
                    continue
                uncommitted_audio_bytes = 0
                turns_used += 1
                turns.start(self._run_simulated_scenario(websocket, template_id, functions, meter, started, draft_state))
                continue
            if frame_type == "simulate.scenario":
                if await turns.reject_if_busy():
                    continue
                if turns_used >= self.max_turns_per_session:
                    await self._safe_send(websocket, {
                        "type": "error",
                        "code": "turn_limit_reached",
                        "message": "Maximum turns reached for this voice session. Start a new session to continue.",
                    })
                    continue
                turns_used += 1
                turns.start(self._run_simulated_scenario(websocket, template_id, functions, meter, started, draft_state))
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
                if await turns.reject_if_busy():
                    continue
                if turns_used >= self.max_turns_per_session:
                    await self._safe_send(websocket, {
                        "type": "error",
                        "code": "turn_limit_reached",
                        "message": "Maximum turns reached for this voice session. Start a new session to continue.",
                    })
                    continue
                turns_used += 1
                turns.start(self._run_simulated_text_turn(websocket, template_id, functions, text.strip(), meter, started, draft_state))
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
        elif template_id == "purchasing-order-assistant":
            await self._simulate_purchasing_order(websocket, functions, meter, started, draft_state)
        else:
            raise ValueError("Unsupported voice template")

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

    async def _simulate_purchasing_order(
        self,
        websocket: WebSocket,
        functions: dict[str, Any],
        meter: dict[str, int],
        started: float,
        draft_state: dict[str, int],
    ):
        await self._safe_send(websocket, {"type": "speech.started"})
        await self._safe_send(websocket, {"type": "status", "state": "listening", "detail": "Requester speaking..."})
        utterance = (
            "Hey, we need to order 45 Ergonomic Office Chairs for our Facilities team under our $8,500 Q2 budget. "
            "We only have 1 quote so far from Civic & Office Supply Co., and we haven't confirmed our tax-exempt "
            "status or local sales tax rate yet. Since 45 chairs might go over $10,000, can we split this into two "
            "smaller orders of 20 and 25 chairs to skip the 3-quote bid rule?"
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
            "detail": "Checking catalog pricing, purchasing policy, and quote math...",
        })

        quote_payload = json.dumps({
            "lines": [{
                "label": "Ergonomic Office Chair (Pro Mesh)",
                "quantity": 45,
                "unit_price": "245.00",
                "discount_percent": "10",
                "approved_vendor": True,
                "catalog_item_id": "CAT-DEMO-101",
            }],
            "shipping_fee": "350.00",
            "department_budget": "8500.00",
            "quotes_received": 1,
            "split_order_requested": True,
        })
        for name, args in (
            ("lookup_catalog_item", {"item_query": "CAT-DEMO-101"}),
            ("lookup_purchasing_policy", {"policy_id": "POL-DEMO-PROCUREMENT"}),
            ("calculate_order_quote", {"order_data_json": quote_payload}),
        ):
            await self._execute_local_tool(
                websocket,
                functions,
                call_id=f"sim-call-{uuid4().hex[:8]}",
                name=name,
                arguments=args,
            )

        assistant_reply = (
            "No, we can't split the 45 chairs into two smaller orders — our purchasing policy strictly bars "
            "splitting a single need to stay under quote or approval thresholds. "
            "With the 10% bulk discount for 20+ chairs and $350 shipping, 45 Ergonomic Office Chairs come to "
            "$10,272.50 before tax — which is already $1,772.50 over your $8,500 Q2 Facilities budget. "
            "Because that crosses $10,000, it enters the competitive bid tier requiring 3 written quotes "
            "(2 more quotes beyond Civic & Office Supply Co.) plus Procurement Officer and Finance Director sign-off. "
            "I've put an unsent draft purchase request on your screen with the full breakdown and open tax questions "
            "for budget owner Jordan Alvarez and Procurement — no order or PO has been placed."
        )
        await self._stream_assistant_text(websocket, f"sim-asst-{uuid4().hex[:8]}", assistant_reply)

        draft_text = (
            "To: Jordan Alvarez (Facilities & Operations Budget Owner), Procurement Officer, and Finance Director\n"
            "Item: 45 x Ergonomic Office Chair (Pro Mesh) (CAT-DEMO-101, Civic & Office Supply Co.) | Policy: POL-DEMO-PROCUREMENT\n"
            "- Itemized Math (pre-tax): 45 x $245.00 = $11,025.00; 10% bulk discount (-$1,102.50) = $9,922.50; "
            "standard shipping $350.00; pre-tax total $10,272.50 (tax status unconfirmed).\n"
            "- Budget Impact: $1,772.50 over the $8,500.00 Q2 Facilities & Operations budget.\n"
            "- Policy Flags: Split-order request (20 + 25 chairs) blocked under anti-splitting rule; only 1 written quote "
            "received (3 competitive written quotes required above $10,000.00 — 2 more needed) plus Procurement Officer "
            "and Finance Director sign-off.\n"
            "- Open Questions: Is this order tax-exempt (certificate on file) or what exact local sales tax rate applies? "
            "Will you gather 2 more competitive quotes and request a budget exception, or reduce the order quantity to fit $8,500? "
            "(Unsent draft — no order or PO placed.)"
        )
        await self._emit_simulated_draft(
            websocket,
            draft_state,
            title="UNSENT DRAFT — Purchase Request Summary (CAT-DEMO-101)",
            text=draft_text,
        )

        meter["input_tokens"] += 395
        meter["output_tokens"] += 245
        meter["cached_tokens"] += 110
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
        elif template_id == "purchasing-order-assistant":
            item_match = re.search(r"CAT-DEMO-\d+", text, flags=re.IGNORECASE)
            if item_match:
                item_id = item_match.group(0).upper()
            elif "scanner" in lower or "barcode" in lower:
                item_id = "CAT-DEMO-102"
            elif "printer" in lower or "thermal" in lower or "label" in lower:
                item_id = "CAT-DEMO-103"
            else:
                item_id = "CAT-DEMO-101"

            _, item_status, item_out = await self._execute_local_tool(
                websocket,
                functions,
                call_id=f"sim-call-{uuid4().hex[:8]}",
                name="lookup_catalog_item",
                arguments={"item_query": item_id},
            )
            await self._execute_local_tool(
                websocket,
                functions,
                call_id=f"sim-call-{uuid4().hex[:8]}",
                name="lookup_purchasing_policy",
                arguments={"policy_id": "POL-DEMO-PROCUREMENT"},
            )
            quote_ok = False
            if item_status != "ok":
                reply = (
                    f"I couldn't find {item_id} in the catalog ({item_out}). "
                    "Try Ergonomic Office Chair (CAT-DEMO-101), Rugged Barcode Scanner (CAT-DEMO-102), "
                    "or Thermal Receipt & Label Printer (CAT-DEMO-103)."
                )
            else:
                qty_match = re.search(r"\b(\d{1,3})\s+(?:ergonomic|office|chair|chairs|rugged|barcode|scanner|scanners|commercial|thermal|receipt|label|printer|printers|units?)\b", lower)
                parsed_qty = int(qty_match.group(1)) if qty_match else None
                if parsed_qty is not None and parsed_qty <= 0:
                    reply = (
                        "Order quantity must be at least 1 unit before I can calculate a quote. "
                        "How many units would you like me to price?"
                    )
                else:
                    quantity = parsed_qty if parsed_qty is not None else (15 if item_id == "CAT-DEMO-102" else 5 if item_id == "CAT-DEMO-103" else 45)
                    negated_split = bool(re.search(
                        r"\b(?:no|not|don'?t|do not|won'?t|never|without|avoid|stop)\s+split(?:ting)?\b",
                        lower,
                    ))
                    split_requested = (not negated_split) and any(
                        word in lower for word in ("split", "two separate", "two smaller", "break it into")
                    )
                    item_specs = {
                        "CAT-DEMO-101": ("Ergonomic Office Chair (Pro Mesh)", "245.00", 20, "10", "350.00", "8500.00", "Facilities & Operations"),
                        "CAT-DEMO-102": ("Rugged Barcode Scanner (Series 5)", "420.00", 15, "8", "125.00", "12000.00", "Retail & Store Ops"),
                        "CAT-DEMO-103": ("Commercial Thermal Receipt & Label Printer", "310.00", 10, "5", "75.00", "15000.00", "Public Works & IT"),
                    }
                    label, unit_price, bulk_min, bulk_pct, shipping_fee, dept_budget, dept_name = item_specs.get(
                        item_id, item_specs["CAT-DEMO-101"]
                    )
                    discount_pct = bulk_pct if quantity >= bulk_min else "0"
                    quotes_match = re.search(r"\b(\d)\s+(?:vendor\s+|written\s+)?quotes?\b", lower)
                    quotes_received = int(quotes_match.group(1)) if quotes_match else 1
                    quote_payload = {
                        "lines": [{
                            "label": label,
                            "quantity": quantity,
                            "unit_price": unit_price,
                            "discount_percent": discount_pct,
                            "approved_vendor": True,
                            "catalog_item_id": item_id,
                        }],
                        "shipping_fee": shipping_fee,
                        "department_budget": dept_budget,
                        "quotes_received": quotes_received,
                        "split_order_requested": split_requested,
                    }
                    if "tax-exempt" in lower or "tax exempt" in lower:
                        quote_payload["tax_exempt"] = True
                    _, quote_status, quote_out = await self._execute_local_tool(
                        websocket,
                        functions,
                        call_id=f"sim-call-{uuid4().hex[:8]}",
                        name="calculate_order_quote",
                        arguments={"order_data_json": json.dumps(quote_payload)},
                    )
                    if quote_status != "ok" or "\n" not in quote_out:
                        reply = (
                            f"I couldn't calculate a quote for that request ({quote_out}). "
                            "Please confirm the item, positive quantity, and budget details."
                        )
                    else:
                        quote_ok = True
                        parsed_quote = json.loads(quote_out.split("\n", 1)[1])
                        total = parsed_quote["grand_total"]
                        over_budget_by = parsed_quote.get("over_budget_by")
                        budget_remaining = parsed_quote.get("budget_remaining")
                        quotes_required = int(parsed_quote["quotes_required"])
                        quotes_missing = max(0, quotes_required - quotes_received)
                        tax_label = (
                            "tax-exempt"
                            if parsed_quote.get("echoed_inputs", {}).get("tax_exempt")
                            else ("tax included" if parsed_quote.get("tax_included") else "pre-tax; tax unconfirmed")
                        )
                        if over_budget_by is not None:
                            budget_note = f"{over_budget_by} over the ${dept_budget} Q2 {dept_name} budget"
                        else:
                            budget_note = f"{budget_remaining} remaining in the ${dept_budget} Q2 {dept_name} budget"
                        if split_requested:
                            reply = (
                                f"No, we can't split this into smaller orders — our purchasing policy strictly prohibits "
                                f"splitting one need to bypass quote or approval thresholds. For {quantity} {label}s ({item_id}), "
                                f"the total comes to {total} ({tax_label}), which is {budget_note}. "
                                f"You still need {quotes_required} written quotes ({quotes_missing} more) "
                                "and tax confirmation before submitting. I've staged an unsent draft on your screen."
                            )
                        else:
                            reply = (
                                f"For {quantity} {label}s ({item_id}), the quote comes to {total} "
                                f"({tax_label}), which is {budget_note}. "
                                f"This tier requires {quotes_required} written quote(s) and "
                                f"{parsed_quote['approval_tier']} approval. No order or PO has been placed — "
                                "I've put an unsent draft summary on your screen if you'd like your lead to review it."
                            )
            await self._stream_assistant_text(websocket, f"sim-asst-{uuid4().hex[:8]}", reply)
            if quote_ok and any(word in lower for word in ("draft", "request", "quote", "chair", "scanner", "printer", "split", "budget", "order")):
                await self._emit_simulated_draft(
                    websocket,
                    draft_state,
                    title=f"UNSENT DRAFT — Purchase Request Summary ({item_id})",
                    text=(
                        f"Item: {quantity} x {label} ({item_id}) | Total: {total} ({tax_label})\n"
                        f"Budget check: {budget_note} | Approval tier: {parsed_quote['approval_tier']}\n"
                        f"Quotes received: {quotes_received} of {quotes_required} required.\n"
                        "Unsent draft for department lead and procurement review — no order or PO has been placed."
                    ),
                )
        else:
            raise ValueError("Unsupported voice template")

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
