"""Microsoft Foundry Voice Live backend bridge and deterministic practice walkthroughs.

Bridges browser PCM16 24kHz audio + text turns over a same-origin WebSocket (`/api/voice/session`)
to the Foundry Voice Live Realtime WebSocket using keyless Entra managed identity tokens, while
executing local read-only demo tools and emitting structured receipts and handoff drafts.

In local preview mode (or when `mode=simulate`), runs deterministic practice walkthroughs backed
by the Lab's real local demo tools without requiring Azure credentials or billable calls.

The implementation is split by responsibility across the `voice_live_*` modules; this module
re-exports their public names so existing imports keep working.
"""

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
    MAX_AUDIO_CHUNK_BYTES,
    MAX_AUDIO_CHUNK_B64_CHARS,
    MAX_UNCOMMITTED_AUDIO_BYTES,
    MAX_CLIENT_FRAME_BYTES,
    MAX_UPSTREAM_MSG_BYTES,
    MAX_TEXT_CHARS,
    MAX_TOOL_CALLS_PER_TURN,
    MAX_DRAFTED_ITEMS_PER_SESSION,
    MAX_TURNS_PER_SESSION,
    MAX_CLIENT_FRAMES_PER_MINUTE,
    HANDOFF_DRAFT_TOOL_NAME,
    MAX_BUFFERED_TRANSCRIPT_CHARS,
    INTERRUPTED_DETAIL,
    select_input_transcription_model,
)
from voice_live_tools import voice_tool_specs, VoiceLiveToolsMixin
from voice_live_drafts import extract_handoff_draft
from voice_live_agents import VOICE_INSTRUCTIONS_ADDENDUM, VOICE_AGENTS, VOICE_AGENT_MAP, resolve_voice_runtime
from voice_live_protocol import build_voice_live_ws_url, build_session_update_payload
from voice_live_relay import VoiceLiveRelayMixin
from voice_live_simulated import VoiceLiveSimulationMixin
from voice_live_service import VoiceLiveService

__all__ = [
    "DEFAULT_API_VERSION",
    "DEFAULT_IDLE_TIMEOUT_SECONDS",
    "DEFAULT_MAX_SESSION_DURATION_SECONDS",
    "DEFAULT_SIMULATE_STEP_DELAY",
    "DEFAULT_VOICE_MODEL",
    "FOUNDRY_SCOPE",
    "HANDOFF_DRAFT_TOOL_NAME",
    "INTERRUPTED_DETAIL",
    "LOGGER",
    "MAX_AUDIO_CHUNK_B64_CHARS",
    "MAX_AUDIO_CHUNK_BYTES",
    "MAX_BUFFERED_TRANSCRIPT_CHARS",
    "MAX_CLIENT_FRAMES_PER_MINUTE",
    "MAX_CLIENT_FRAME_BYTES",
    "MAX_CONCURRENT_SESSIONS",
    "MAX_DRAFTED_ITEMS_PER_SESSION",
    "MAX_TEXT_CHARS",
    "MAX_TOOL_CALLS_PER_TURN",
    "MAX_TURNS_PER_SESSION",
    "MAX_UNCOMMITTED_AUDIO_BYTES",
    "MAX_UPSTREAM_MSG_BYTES",
    "SAMPLE_RATE_HZ",
    "VOICE_AGENTS",
    "VOICE_AGENT_MAP",
    "VOICE_INSTRUCTIONS_ADDENDUM",
    "VoiceLiveRelayMixin",
    "VoiceLiveService",
    "VoiceLiveSimulationMixin",
    "VoiceLiveToolsMixin",
    "build_session_update_payload",
    "build_voice_live_ws_url",
    "extract_handoff_draft",
    "resolve_voice_runtime",
    "select_input_transcription_model",
    "voice_tool_specs",
]
