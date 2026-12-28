"""Voice Live Realtime protocol: upstream URL, session.update payload, event names and frame validation."""

from __future__ import annotations

import base64
import binascii
import re
from typing import Any
from urllib.parse import urlencode, urlparse


from voice_live_config import (
    DEFAULT_VOICE_MODEL,
    DEFAULT_API_VERSION,
    SAMPLE_RATE_HZ,
    MAX_AUDIO_CHUNK_BYTES,
    MAX_AUDIO_CHUNK_B64_CHARS,
    select_input_transcription_model,
)
from voice_live_tools import voice_tool_specs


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
