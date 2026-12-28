"""Voice Live configuration: defaults, session limits and model selection."""

from __future__ import annotations

import logging
import re




LOGGER = logging.getLogger("uvicorn.error")
FOUNDRY_SCOPE = "https://ai.azure.com/.default"
DEFAULT_VOICE_MODEL = "gpt-realtime-2.1"
DEFAULT_API_VERSION = "2026-07-15"
_MAI_TRANSCRIBE_2_MIN_API_VERSION = (2026, 7, 15)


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
