export type VoiceAgentProfile = {
  template_id: string
  label: string
  voice: string
  role: string
  sample_utterances: string[]
  simulated_script_available: boolean
}

export type VoiceConfig = {
  enabled: boolean
  live_available: boolean
  reason: string | null
  api_version: string
  model: string
  sample_rate_hz: number
  agents: VoiceAgentProfile[]
}

export type VoiceMode = 'live' | 'simulate'

export type VoiceServerState =
  'listening' | 'thinking' | 'calling_tool' | 'speaking' | 'idle'

export type VoiceCallState = VoiceServerState | 'connecting' | 'error'

export type VoiceClientMessage =
  | { type: 'audio.append'; audio: string }
  | { type: 'audio.commit' }
  | { type: 'text.send'; text: string }
  | { type: 'simulate.scenario' }
  | { type: 'response.cancel' }
  | { type: 'session.close' }

export type VoiceServerEvent =
  | {
      type: 'session.ready'
      session_id: string
      mode: VoiceMode
      template_id: string
      voice: string
      model: string
      sample_rate_hz: number
    }
  | {
      type: 'status'
      state: VoiceServerState
      detail: string
    }
  | {
      type: 'transcript.user'
      item_id: string
      text: string
      final: boolean
    }
  | {
      type: 'transcript.assistant.delta'
      item_id: string
      delta: string
    }
  | {
      type: 'transcript.assistant.done'
      item_id: string
      text: string
    }
  | {
      type: 'audio.delta'
      audio: string
    }
  | {
      type: 'audio.done'
    }
  | {
      type: 'speech.started'
    }
  | {
      type: 'tool.start'
      call_id: string
      name: string
      arguments: Record<string, unknown> | string
    }
  | {
      type: 'tool.receipt'
      call_id: string
      name: string
      arguments: Record<string, unknown> | string
      output: unknown
      status: 'ok' | 'error'
      duration_ms?: number
    }
  | {
      type: 'handoff.draft'
      title: string
      text: string
    }
  | {
      type: 'meter.update'
      input_tokens: number
      output_tokens: number
      cached_tokens: number
      elapsed_ms: number
    }
  | {
      type: 'error'
      code: string
      message: string
    }

export type VoiceTranscriptEntry = {
  id: string
  speaker: 'caller' | 'agent'
  text: string
  final: boolean
  timestamp: string
}

export type VoiceToolReceipt = {
  call_id: string
  name: string
  arguments: Record<string, unknown> | string
  output?: unknown
  status: 'running' | 'ok' | 'error'
  duration_ms?: number
}

export type VoiceHandoffDraft = {
  title: string
  text: string
}

export type VoiceSessionMeter = {
  session_id: string | null
  mode: VoiceMode | null
  model: string
  voice: string
  api_version: string
  sample_rate_hz: number
  input_tokens: number
  output_tokens: number
  cached_tokens: number
  elapsed_ms: number
}

export type VoiceSessionError = {
  code: string
  message: string
}

export type VoiceSessionState = {
  active: boolean
  connected: boolean
  callState: VoiceCallState
  statusDetail: string
  transcript: VoiceTranscriptEntry[]
  activeAssistantItemId: string | null
  receipts: VoiceToolReceipt[]
  handoffDraft: VoiceHandoffDraft | null
  meter: VoiceSessionMeter
  error: VoiceSessionError | null
  bargeInCount: number
  // True after the user presses Interrupt until the server confirms; late events for the cancelled turn are ignored.
  interrupting: boolean
}
