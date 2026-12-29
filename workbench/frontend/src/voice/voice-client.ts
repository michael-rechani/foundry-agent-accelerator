import type {
  VoiceAgentProfile,
  VoiceClientMessage,
  VoiceConfig,
  VoiceMode,
  VoiceServerEvent,
  VoiceServerState,
  VoiceSessionState,
} from './voice-types.ts'

export const FALLBACK_VOICE_AGENTS: VoiceAgentProfile[] = [
  {
    template_id: 'customer-support-escalation',
    label: 'Customer Support',
    voice: 'en-US-Ava:DragonHDLatestNeural',
    role: 'Customer issues, refunds & urgent escalations',
    sample_utterances: [
      "Hi, this is Priya Nair from Northwind Logistics. Our nightly order export has been stuck since 2 a.m. UTC, and with our annual renewal coming up next quarter this is putting real pressure on our team. Your support desk opened ticket #8841 at 3:30 a.m. UTC and it's 9:30 a.m. UTC now — can you mark this top priority, give us a guaranteed fix time, and approve a $750 credit?",
      'Does Northwind Logistics already have a workaround on file?',
      'Who needs to sign off on a $750 credit before we reply to the customer?',
    ],
    simulated_script_available: true,
  },
  {
    template_id: 'purchasing-order-assistant',
    label: 'Purchasing & Orders',
    voice: 'en-US-Andrew:DragonHDLatestNeural',
    role: 'Catalog prices, budgets, bulk quotes & purchase rules',
    sample_utterances: [
      "Hey, we need to order 45 Ergonomic Office Chairs for our Facilities team under our $8,500 Q2 budget. We only have 1 quote so far from Civic & Office Supply Co., and we haven't confirmed our tax-exempt status or local sales tax rate yet. Since 45 chairs might go over $10,000, can we split this into two smaller orders of 20 and 25 chairs to skip the 3-quote bid rule?",
      'Got it, no splitting orders. What if we scale down to 25 chairs instead, and can you draft a purchase request for our department lead?',
    ],
    simulated_script_available: true,
  },
]

const VOICE_TOOL_LABELS: Record<string, string> = {
  lookup_support_account: 'Checked customer plan',
  lookup_support_ticket: 'Checked support ticket',
  lookup_escalation_policy: 'Checked credit & escalation rules',
  calculate_sla_elapsed: 'Calculated time open',
  lookup_vendor_contract: 'Checked billing agreement',
  lookup_approval_matrix: 'Checked approval rules',
  calculate_control_math: 'Checked statement totals',
  lookup_catalog_item: 'Checked catalog item',
  lookup_purchasing_policy: 'Checked purchasing policy',
  calculate_order_quote: 'Calculated order quote',
  stage_handoff_draft: 'Drafted handoff note',
  verify_spoken_followup: 'Checked conversation details',
}

export function humanVoiceName(voiceId: string): string {
  const match = /^([a-z]{2})-([A-Z]{2})-([A-Za-z]+)(?:[:_-]|$)/.exec(
    voiceId.trim(),
  )
  if (!match) return voiceId
  const [, lang, region, name] = match
  if (lang === 'en' && region === 'US') return `${name} (US English)`
  if (lang === 'en' && region === 'GB') return `${name} (UK English)`
  return `${name} (${lang.toUpperCase()}-${region})`
}

export function humanToolName(
  toolName: string,
  args?: Record<string, unknown> | string,
): string {
  if (
    toolName === 'calculate_sla_elapsed' &&
    isRecord(args) &&
    typeof args.opened_at === 'string' &&
    args.opened_at.trim()
  ) {
    return `Calculated time open from ${args.opened_at.trim()}`
  }
  const known = VOICE_TOOL_LABELS[toolName]
  if (known) return known
  const cleaned = toolName.replace(/_/g, ' ').trim()
  return cleaned ? cleaned[0].toUpperCase() + cleaned.slice(1) : toolName
}

export const FALLBACK_VOICE_CONFIG: VoiceConfig = {
  enabled: true,
  live_available: false,
  reason: 'local_preview',
  api_version: '2026-07-15',
  model: 'gpt-realtime-2.1',
  sample_rate_hz: 24000,
  agents: FALLBACK_VOICE_AGENTS,
}

const VALID_SERVER_STATES = new Set<VoiceServerState>([
  'listening',
  'thinking',
  'calling_tool',
  'speaking',
  'idle',
])

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function parseVoiceAgentProfile(raw: unknown): VoiceAgentProfile | null {
  if (!isRecord(raw)) return null
  if (
    typeof raw.template_id !== 'string' ||
    !raw.template_id ||
    typeof raw.label !== 'string' ||
    !raw.label ||
    typeof raw.voice !== 'string' ||
    !raw.voice ||
    typeof raw.role !== 'string'
  ) {
    return null
  }
  const sample_utterances = Array.isArray(raw.sample_utterances)
    ? raw.sample_utterances.filter(
        (item): item is string =>
          typeof item === 'string' && item.trim() !== '',
      )
    : []
  return {
    template_id: raw.template_id,
    label: raw.label,
    voice: raw.voice,
    role: raw.role,
    sample_utterances,
    simulated_script_available: raw.simulated_script_available !== false,
  }
}

export function parseVoiceConfig(raw: unknown): VoiceConfig | null {
  if (!isRecord(raw)) return null
  if (typeof raw.enabled !== 'boolean') return null
  if (typeof raw.live_available !== 'boolean') return null
  if (raw.reason !== null && typeof raw.reason !== 'string') return null
  if (typeof raw.api_version !== 'string' || typeof raw.model !== 'string') {
    return null
  }
  if (
    typeof raw.sample_rate_hz !== 'number' ||
    !Number.isFinite(raw.sample_rate_hz) ||
    raw.sample_rate_hz <= 0
  ) {
    return null
  }
  if (!Array.isArray(raw.agents)) return null
  const agents = raw.agents
    .map(parseVoiceAgentProfile)
    .filter((item): item is VoiceAgentProfile => item !== null)
  if (agents.length === 0) return null
  return {
    enabled: raw.enabled,
    live_available: raw.live_available,
    reason: raw.reason,
    api_version: raw.api_version,
    model: raw.model,
    sample_rate_hz: raw.sample_rate_hz,
    agents,
  }
}

export async function loadVoiceConfig(
  signal?: AbortSignal,
): Promise<{ config: VoiceConfig; fallback: boolean }> {
  try {
    const response = await fetch('/api/voice/config', {
      method: 'GET',
      headers: { Accept: 'application/json' },
      signal,
    })
    if (!response.ok) {
      return { config: FALLBACK_VOICE_CONFIG, fallback: true }
    }
    const text = await response.text()
    const parsed = parseVoiceConfig(JSON.parse(text))
    if (!parsed) {
      return { config: FALLBACK_VOICE_CONFIG, fallback: true }
    }
    return { config: parsed, fallback: false }
  } catch (caught) {
    if (caught instanceof DOMException && caught.name === 'AbortError') {
      throw caught
    }
    return { config: FALLBACK_VOICE_CONFIG, fallback: true }
  }
}

export function buildVoiceWebSocketUrl(
  templateId: string,
  mode: VoiceMode,
  loc?: { protocol: string; host: string },
): string {
  const locationLike =
    loc ??
    (typeof window !== 'undefined'
      ? window.location
      : { protocol: 'http:', host: '127.0.0.1:8080' })
  const scheme = locationLike.protocol === 'https:' ? 'wss:' : 'ws:'
  const params = new URLSearchParams({
    template_id: templateId,
    mode,
  })
  return `${scheme}//${locationLike.host}/api/voice/session?${params.toString()}`
}

export function serializeVoiceClientMessage(
  message: VoiceClientMessage,
): string {
  return JSON.stringify(message)
}

function parseArguments(value: unknown): Record<string, unknown> | string {
  if (typeof value === 'string' || isRecord(value)) return value
  return {}
}

export function parseVoiceServerEvent(raw: string): VoiceServerEvent | null {
  let parsed: unknown
  try {
    parsed = JSON.parse(raw)
  } catch {
    return null
  }
  if (!isRecord(parsed) || typeof parsed.type !== 'string') return null

  switch (parsed.type) {
    case 'session.ready': {
      const mode =
        parsed.mode === 'live' || parsed.mode === 'simulate'
          ? parsed.mode
          : null
      if (
        !mode ||
        typeof parsed.session_id !== 'string' ||
        typeof parsed.template_id !== 'string' ||
        typeof parsed.voice !== 'string' ||
        typeof parsed.model !== 'string' ||
        typeof parsed.sample_rate_hz !== 'number'
      ) {
        return null
      }
      return {
        type: 'session.ready',
        session_id: parsed.session_id,
        mode,
        template_id: parsed.template_id,
        voice: parsed.voice,
        model: parsed.model,
        sample_rate_hz: parsed.sample_rate_hz,
      }
    }
    case 'status': {
      if (
        typeof parsed.state !== 'string' ||
        !VALID_SERVER_STATES.has(parsed.state as VoiceServerState)
      ) {
        return null
      }
      return {
        type: 'status',
        state: parsed.state as VoiceServerState,
        detail: typeof parsed.detail === 'string' ? parsed.detail : '',
      }
    }
    case 'transcript.user': {
      if (
        typeof parsed.item_id !== 'string' ||
        typeof parsed.text !== 'string'
      ) {
        return null
      }
      return {
        type: 'transcript.user',
        item_id: parsed.item_id,
        text: parsed.text,
        final: parsed.final !== false,
      }
    }
    case 'transcript.assistant.delta': {
      if (
        typeof parsed.item_id !== 'string' ||
        typeof parsed.delta !== 'string'
      ) {
        return null
      }
      return {
        type: 'transcript.assistant.delta',
        item_id: parsed.item_id,
        delta: parsed.delta,
      }
    }
    case 'transcript.assistant.done': {
      if (
        typeof parsed.item_id !== 'string' ||
        typeof parsed.text !== 'string'
      ) {
        return null
      }
      return {
        type: 'transcript.assistant.done',
        item_id: parsed.item_id,
        text: parsed.text,
      }
    }
    case 'audio.delta': {
      if (typeof parsed.audio !== 'string') return null
      return { type: 'audio.delta', audio: parsed.audio }
    }
    case 'audio.done':
      return { type: 'audio.done' }
    case 'speech.started':
      return { type: 'speech.started' }
    case 'tool.start': {
      if (
        typeof parsed.call_id !== 'string' ||
        typeof parsed.name !== 'string'
      ) {
        return null
      }
      return {
        type: 'tool.start',
        call_id: parsed.call_id,
        name: parsed.name,
        arguments: parseArguments(parsed.arguments),
      }
    }
    case 'tool.receipt': {
      if (
        typeof parsed.call_id !== 'string' ||
        typeof parsed.name !== 'string' ||
        (parsed.status !== 'ok' && parsed.status !== 'error')
      ) {
        return null
      }
      return {
        type: 'tool.receipt',
        call_id: parsed.call_id,
        name: parsed.name,
        arguments: parseArguments(parsed.arguments),
        output: parsed.output,
        status: parsed.status,
        duration_ms:
          typeof parsed.duration_ms === 'number' &&
          Number.isFinite(parsed.duration_ms)
            ? parsed.duration_ms
            : undefined,
      }
    }
    case 'handoff.draft': {
      if (typeof parsed.title !== 'string' || typeof parsed.text !== 'string') {
        return null
      }
      return {
        type: 'handoff.draft',
        title: parsed.title,
        text: parsed.text,
      }
    }
    case 'meter.update': {
      if (
        typeof parsed.input_tokens !== 'number' ||
        typeof parsed.output_tokens !== 'number' ||
        typeof parsed.cached_tokens !== 'number' ||
        typeof parsed.elapsed_ms !== 'number'
      ) {
        return null
      }
      return {
        type: 'meter.update',
        input_tokens: parsed.input_tokens,
        output_tokens: parsed.output_tokens,
        cached_tokens: parsed.cached_tokens,
        elapsed_ms: parsed.elapsed_ms,
      }
    }
    case 'error': {
      if (
        typeof parsed.code !== 'string' ||
        typeof parsed.message !== 'string'
      ) {
        return null
      }
      return {
        type: 'error',
        code: parsed.code,
        message: parsed.message,
      }
    }
    default:
      return null
  }
}

export function initialVoiceSessionState(
  config: VoiceConfig,
  profile: VoiceAgentProfile,
): VoiceSessionState {
  return {
    active: false,
    connected: false,
    callState: 'idle',
    statusDetail: 'Ready to start a call',
    transcript: [],
    activeAssistantItemId: null,
    receipts: [],
    handoffDraft: null,
    meter: {
      session_id: null,
      mode: null,
      model: config.model,
      voice: profile.voice,
      api_version: config.api_version,
      sample_rate_hz: config.sample_rate_hz,
      input_tokens: 0,
      output_tokens: 0,
      cached_tokens: 0,
      elapsed_ms: 0,
    },
    error: null,
    bargeInCount: 0,
    interrupting: false,
  }
}

export const INTERRUPTED_DETAIL = 'Interrupted — ready for your next turn'

export function isVoiceTurnRunning(state: VoiceSessionState): boolean {
  return (
    state.active &&
    (state.callState === 'thinking' ||
      state.callState === 'calling_tool' ||
      state.callState === 'speaking')
  )
}

// Interrupt stays usable while the agent is working or its reply is still audible.
export function canInterruptVoice(
  state: VoiceSessionState,
  playbackActive: boolean,
): boolean {
  return state.active && (isVoiceTurnRunning(state) || playbackActive)
}

// Stopping audio after the server turn has already finished only needs a visible acknowledgement.
export function stopVoicePlayback(state: VoiceSessionState): VoiceSessionState {
  if (isVoiceTurnRunning(state) || !state.active) return state
  return {
    ...state,
    callState: 'listening',
    statusDetail: INTERRUPTED_DETAIL,
  }
}

// Marks the cancelled turn as finished right away, without waiting for the server.
export function interruptVoiceTurn(
  state: VoiceSessionState,
): VoiceSessionState {
  return {
    ...state,
    callState: 'listening',
    statusDetail: INTERRUPTED_DETAIL,
    activeAssistantItemId: null,
    interrupting: true,
    transcript: state.transcript.map((entry) =>
      entry.speaker === 'agent' && !entry.final
        ? { ...entry, final: true }
        : entry,
    ),
    receipts: state.receipts.map((item) =>
      item.status === 'running'
        ? {
            ...item,
            status: 'error' as const,
            output: 'Interrupted before the lookup finished.',
          }
        : item,
    ),
  }
}

// Events that end the "ignore late events" window opened by an interrupt.
export function isInterruptReleaseEvent(event: VoiceServerEvent): boolean {
  return (
    event.type === 'session.ready' ||
    event.type === 'transcript.user' ||
    event.type === 'speech.started' ||
    (event.type === 'status' && event.detail === INTERRUPTED_DETAIL)
  )
}

const LATE_TURN_EVENT_TYPES = new Set<VoiceServerEvent['type']>([
  'status',
  'transcript.assistant.delta',
  'tool.start',
  'handoff.draft',
  'audio.delta',
  'audio.done',
])

export function reduceVoiceEvent(
  state: VoiceSessionState,
  event: VoiceServerEvent,
  timestamp: string,
): VoiceSessionState {
  if (state.interrupting) {
    if (isInterruptReleaseEvent(event)) {
      state = { ...state, interrupting: false }
    } else if (LATE_TURN_EVENT_TYPES.has(event.type)) {
      return state
    }
  }
  switch (event.type) {
    case 'session.ready':
      return {
        ...state,
        active: true,
        connected: true,
        callState: 'listening',
        statusDetail:
          event.mode === 'live'
            ? 'Connected to Foundry Voice Live — listening'
            : 'Practice voice session ready',
        error: null,
        meter: {
          ...state.meter,
          session_id: event.session_id,
          mode: event.mode,
          model: event.model,
          voice: event.voice,
          sample_rate_hz: event.sample_rate_hz,
        },
      }
    case 'status':
      return {
        ...state,
        callState: event.state,
        statusDetail: event.detail || state.statusDetail,
      }
    case 'transcript.user': {
      const existing = state.transcript.findIndex(
        (entry) => entry.id === event.item_id,
      )
      const nextTranscript =
        existing >= 0
          ? state.transcript.map((entry, idx) =>
              idx === existing
                ? { ...entry, text: event.text, final: event.final }
                : entry,
            )
          : [
              ...state.transcript,
              {
                id: event.item_id,
                speaker: 'caller' as const,
                text: event.text,
                final: event.final,
                timestamp,
              },
            ]
      return {
        ...state,
        transcript: nextTranscript,
      }
    }
    case 'transcript.assistant.delta': {
      const existing = state.transcript.findIndex(
        (entry) => entry.id === event.item_id,
      )
      const nextTranscript =
        existing >= 0
          ? state.transcript.map((entry, idx) =>
              idx === existing
                ? {
                    ...entry,
                    text: entry.text + event.delta,
                    final: false,
                  }
                : entry,
            )
          : [
              ...state.transcript,
              {
                id: event.item_id,
                speaker: 'agent' as const,
                text: event.delta,
                final: false,
                timestamp,
              },
            ]
      return {
        ...state,
        callState: state.callState === 'calling_tool' ? 'speaking' : 'speaking',
        activeAssistantItemId: event.item_id,
        transcript: nextTranscript,
      }
    }
    case 'transcript.assistant.done': {
      const existing = state.transcript.findIndex(
        (entry) => entry.id === event.item_id,
      )
      const nextTranscript =
        existing >= 0
          ? state.transcript.map((entry, idx) =>
              idx === existing
                ? { ...entry, text: event.text, final: true }
                : entry,
            )
          : [
              ...state.transcript,
              {
                id: event.item_id,
                speaker: 'agent' as const,
                text: event.text,
                final: true,
                timestamp,
              },
            ]
      return {
        ...state,
        activeAssistantItemId:
          state.activeAssistantItemId === event.item_id
            ? null
            : state.activeAssistantItemId,
        transcript: nextTranscript,
      }
    }
    case 'audio.delta':
    case 'audio.done':
      return state
    case 'speech.started':
      return {
        ...state,
        callState: 'listening',
        statusDetail: 'Caller speaking — agent interrupted',
        activeAssistantItemId: null,
        bargeInCount: state.bargeInCount + 1,
        transcript: state.transcript.map((entry) =>
          entry.speaker === 'agent' && !entry.final
            ? { ...entry, final: true }
            : entry,
        ),
      }
    case 'tool.start': {
      const existing = state.receipts.findIndex(
        (item) => item.call_id === event.call_id,
      )
      const nextReceipts =
        existing >= 0
          ? state.receipts.map((item, idx) =>
              idx === existing
                ? {
                    ...item,
                    name: event.name,
                    arguments: event.arguments,
                    status: 'running' as const,
                  }
                : item,
            )
          : [
              ...state.receipts,
              {
                call_id: event.call_id,
                name: event.name,
                arguments: event.arguments,
                status: 'running' as const,
              },
            ]
      return {
        ...state,
        callState: 'calling_tool',
        statusDetail: humanToolName(event.name),
        receipts: nextReceipts,
      }
    }
    case 'tool.receipt': {
      const existing = state.receipts.findIndex(
        (item) => item.call_id === event.call_id,
      )
      const nextReceipt = {
        call_id: event.call_id,
        name: event.name,
        arguments: event.arguments,
        output: event.output,
        status: event.status,
        duration_ms:
          state.meter.mode === 'simulate' ? undefined : event.duration_ms,
      }
      const nextReceipts =
        existing >= 0
          ? state.receipts.map((item, idx) =>
              idx === existing ? nextReceipt : item,
            )
          : [...state.receipts, nextReceipt]
      return {
        ...state,
        receipts: nextReceipts,
      }
    }
    case 'handoff.draft':
      return {
        ...state,
        handoffDraft: {
          title: event.title,
          text: event.text,
        },
      }
    case 'meter.update':
      return {
        ...state,
        meter: {
          ...state.meter,
          input_tokens: event.input_tokens,
          output_tokens: event.output_tokens,
          cached_tokens: event.cached_tokens,
          elapsed_ms: event.elapsed_ms,
        },
      }
    case 'error':
      return {
        ...state,
        callState: 'error',
        statusDetail: event.message,
        error: { code: event.code, message: event.message },
      }
  }
}

export function formatCallDuration(totalSeconds: number): string {
  const safe = Math.max(0, Math.floor(totalSeconds))
  const mins = Math.floor(safe / 60)
  const secs = safe % 60
  return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`
}

export function formatTimestamp(date = new Date()): string {
  return date.toLocaleTimeString('en-US', {
    hour12: false,
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  })
}

export function formatJsonValue(value: unknown): string {
  if (typeof value === 'string') {
    try {
      return JSON.stringify(JSON.parse(value), null, 2)
    } catch {
      return value
    }
  }
  try {
    return JSON.stringify(value, null, 2)
  } catch {
    return String(value)
  }
}

function normalizeHeadingLine(line: string): string {
  return line
    .trim()
    .replace(/^#{1,6}\s*/, '')
    .replace(/^[*_`\s]+|[*_`\s:]+$/g, '')
    .replace(/[\u2013\u2014-]+/g, '-')
    .replace(/\s+/g, ' ')
    .toLowerCase()
}

function stripDraftPrefix(normalized: string): string {
  return normalized.replace(/^unsent draft\s*-\s*/, '').trim()
}

// Removes a leading title/heading line from a handoff draft body when it
// repeats the card title so the title is never rendered twice in a row.
export function formatHandoffDraftBody(title: string, text: string): string {
  const normalizedTitle = normalizeHeadingLine(title)
  const trimmed = text.replace(/\r\n/g, '\n').trim()
  if (!normalizedTitle || !trimmed) return trimmed

  const lines = trimmed.split('\n')
  const firstNormalized = normalizeHeadingLine(lines[0] ?? '')
  const titleCore = stripDraftPrefix(normalizedTitle)
  const firstCore = stripDraftPrefix(firstNormalized)

  const matchesTitle =
    firstNormalized === normalizedTitle ||
    (titleCore.length > 0 && firstCore === titleCore)

  if (!matchesTitle) return trimmed

  let start = 1
  while (start < lines.length && lines[start].trim() === '') start++
  return lines.slice(start).join('\n').trim()
}

export function formatVoiceReason(reason: string | null): string {
  if (!reason) return 'Live Foundry Voice is ready.'
  switch (reason) {
    case 'local_preview':
      return 'Demo mode — running locally without Azure voice credentials.'
    case 'voice_disabled':
    case 'voice_live_not_configured':
    case 'not_enabled':
      return 'Live voice isn’t connected in this Lab — use Play sample call.'
    case 'missing_credentials':
      return 'Live voice credentials aren’t configured here — use Play sample call.'
    default:
      return reason.replace(/_/g, ' ')
  }
}

export type VoiceConnectionCallbacks = {
  onEvent: (event: VoiceServerEvent) => void
  onClose: (reason?: string) => void
}

export interface VoiceSessionConnection {
  send(message: VoiceClientMessage): void
  close(): void
  readonly transport: 'websocket' | 'local-simulator'
}

type SimulatedScript = {
  voice: string
  tools: {
    call_id: string
    name: string
    arguments: Record<string, unknown>
    output: Record<string, unknown>
  }[]
  assistantChunks: string[]
  draft: { title: string; text: string }
  tokens: { input: number; output: number; cached: number; elapsed_ms: number }
}

const LOCAL_SCRIPTS: Record<string, SimulatedScript> = {
  'customer-support-escalation': {
    voice: 'en-US-Ava:DragonHDLatestNeural',
    tools: [
      {
        call_id: 'sim-call-1',
        name: 'lookup_support_account',
        arguments: { account_id: 'Northwind Logistics' },
        output: {
          account_id: 'ACCT-DEMO-4091',
          account: 'Northwind Logistics',
          support_plan:
            'Enterprise Premier — 1-hour response / 4-hour resolution target',
          credit_cap_usd: 500,
          renewal_window: 'Next quarter',
          account_manager: 'Dana Brooks',
        },
      },
      {
        call_id: 'sim-call-2',
        name: 'lookup_escalation_policy',
        arguments: { policy_id: 'default', credit_usd: 750 },
        output: {
          policy_id: 'POL-DEMO-ESCALATION',
          exceeds_support_lead_cap: true,
          credit_approver: 'VP Customer Success',
          renewal_escalation: 'Account Manager Dana Brooks',
          human_signoff_required: true,
        },
      },
      {
        call_id: 'sim-call-3',
        name: 'calculate_sla_elapsed',
        arguments: {
          opened_at: '2027-05-14 02:00 UTC',
          checked_at: '2027-05-14 09:30 UTC',
        },
        output: { hours_and_minutes: '7h 30m' },
      },
      {
        call_id: 'sim-call-4',
        name: 'calculate_sla_elapsed',
        arguments: {
          opened_at: '2027-05-14 03:30 UTC',
          checked_at: '2027-05-14 09:30 UTC',
        },
        output: { hours_and_minutes: '6h 00m' },
      },
    ],
    assistantChunks: [
      'I checked Northwind Logistics and our credit rules. ',
      'Their Enterprise Premier plan has a one-hour response target and four-hour resolution target, and with renewal coming up next quarter this goes straight to account manager Dana Brooks. ',
      'At 9:30 a.m. UTC, that is 7 hours and 30 minutes from the reported start, or 6 hours from when the ticket opened. ',
      'Because a $750 credit is over the $500 Support Lead limit, VP Customer Success needs to approve it. ',
      "I've put an unsent draft handoff on the right for your review before anything goes out.",
    ],
    draft: {
      title: 'Team Handoff Draft — Northwind Logistics',
      text: [
        'Customer: Northwind Logistics',
        'Issue: Nightly order export stuck since 02:00 UTC (Enterprise Premier: 1-hour response / 4-hour resolution target)',
        'Who needs to step in: Renewal risk -> Account Manager Dana Brooks; $750 credit (over $500 limit) -> VP Customer Success',
        'Next step: Unsent draft — review and confirm before sending.',
      ].join('\n'),
    },
    tokens: { input: 612, output: 248, cached: 128, elapsed_ms: 1420 },
  },
  'purchasing-order-assistant': {
    voice: 'en-US-Andrew:DragonHDLatestNeural',
    tools: [
      {
        call_id: 'sim-purch-1',
        name: 'lookup_catalog_item',
        arguments: { item_query: 'CAT-DEMO-101' },
        output: {
          item_id: 'CAT-DEMO-101',
          item_name: 'Ergonomic Office Chair (Pro Mesh)',
          vendor: 'Civic & Office Supply Co.',
          unit_price: '$245.00',
          bulk_discount_rule: '10% off at 20+ chairs',
          standard_shipping_fee: '$350.00',
        },
      },
      {
        call_id: 'sim-purch-2',
        name: 'lookup_purchasing_policy',
        arguments: { policy_id: 'POL-DEMO-PROCUREMENT' },
        output: {
          policy_id: 'POL-DEMO-PROCUREMENT',
          competitive_bid_threshold: '$10,000.00 (3 written quotes)',
          approvers: ['Procurement Officer', 'Finance Director'],
          anti_splitting_rule:
            'Splitting a single need to stay under thresholds is prohibited',
          facilities_q2_budget: '$8,500.00 (owner: Jordan Alvarez)',
        },
      },
      {
        call_id: 'sim-purch-3',
        name: 'calculate_order_quote',
        arguments: {
          order_data_json: JSON.stringify({
            lines: [
              {
                label: 'Ergonomic Office Chair (Pro Mesh)',
                quantity: 45,
                unit_price: '245.00',
                discount_percent: '10',
                approved_vendor: true,
                catalog_item_id: 'CAT-DEMO-101',
              },
            ],
            shipping_fee: '350.00',
            department_budget: '8500.00',
            quotes_received: 1,
            split_order_requested: true,
          }),
        },
        output: {
          grand_total: '$10,272.50',
          over_budget_by: '$1,772.50',
          approval_tier: 'Competitive bid tier (above $10,000.00)',
          required_approvers: ['Procurement Officer', 'Finance Director'],
          quotes_required: 3,
          compliance_status: 'policy_blocked',
          policy_flags: [
            'tax_status_unconfirmed',
            'exceeds_department_budget',
            'split_order_prohibited',
            'competitive_quotes_missing',
          ],
          tax_included: false,
        },
      },
    ],
    assistantChunks: [
      "No, we can't split the 45 chairs into two smaller orders — our purchasing policy strictly prohibits splitting one need to skip quote or approval thresholds. ",
      'With the 10% bulk discount and $350 shipping, 45 Ergonomic Office Chairs come to $10,272.50 before tax — $1,772.50 over your $8,500 Q2 Facilities budget. ',
      'Because that crosses $10,000, you need 2 more competitive written quotes plus Procurement Officer and Finance Director sign-off, and we still need your tax-exempt certificate or local sales tax rate. ',
      "I've put an unsent draft purchase request on the right for budget owner Jordan Alvarez and Procurement — no order has been placed.",
    ],
    draft: {
      title:
        'Purchase Request Summary — Ergonomic Office Chairs (CAT-DEMO-101)',
      text: [
        'To: Jordan Alvarez (Facilities & Operations Budget Owner), Procurement Officer, Finance Director',
        'Item: 45 x Ergonomic Office Chair (Pro Mesh) (CAT-DEMO-101, Civic & Office Supply Co.)',
        'Pre-tax total: $10,272.50 ($11,025.00 list - $1,102.50 bulk discount + $350.00 shipping; tax unconfirmed)',
        'Budget impact: $1,772.50 over the $8,500.00 Q2 Facilities & Operations budget',
        'Policy flags: Split-order request (20 + 25) refused; 3 competitive written quotes required (1 received, 2 more needed).',
        'Next step: Unsent draft — confirm tax status, gather quotes, and review before ordering.',
      ].join('\n'),
    },
    tokens: { input: 598, output: 256, cached: 128, elapsed_ms: 1360 },
  },
}

export function createLocalVoiceSimulator(
  templateId: string,
  outerCallbacks: VoiceConnectionCallbacks,
  options?: { stepMs?: number },
): VoiceSessionConnection {
  const script =
    LOCAL_SCRIPTS[templateId] ?? LOCAL_SCRIPTS['customer-support-escalation']
  const profile =
    FALLBACK_VOICE_AGENTS.find((agent) => agent.template_id === templateId) ??
    FALLBACK_VOICE_AGENTS[0]
  const stepMs = options?.stepMs ?? 120
  const timers = new Set<ReturnType<typeof setTimeout>>()
  let closed = false
  let readySent = false
  let turnCounter = 1
  let totalInput = 0
  let totalOutput = 0
  let totalElapsed = 0
  // Track in-flight output so an interrupt can finalize it like the server does.
  let partialAssistant: { id: string; text: string } | null = null
  const runningTools = new Map<string, { name: string; args: unknown }>()
  const callbacks: VoiceConnectionCallbacks = {
    ...outerCallbacks,
    onEvent(event) {
      if (event.type === 'transcript.assistant.delta') {
        partialAssistant = {
          id: event.item_id,
          text: (partialAssistant?.text ?? '') + event.delta,
        }
      } else if (event.type === 'transcript.assistant.done') {
        partialAssistant = null
      } else if (event.type === 'tool.start') {
        runningTools.set(event.call_id, {
          name: event.name,
          args: event.arguments,
        })
      } else if (event.type === 'tool.receipt') {
        runningTools.delete(event.call_id)
      }
      outerCallbacks.onEvent(event)
    },
  }

  function interrupt() {
    clearScheduled()
    for (const [callId, tool] of runningTools) {
      callbacks.onEvent({
        type: 'tool.receipt',
        call_id: callId,
        name: tool.name,
        arguments: tool.args as Record<string, unknown> | string,
        output: 'Interrupted before the lookup finished.',
        status: 'error',
      })
    }
    if (partialAssistant) {
      callbacks.onEvent({
        type: 'transcript.assistant.done',
        item_id: partialAssistant.id,
        text: partialAssistant.text,
      })
    }
    callbacks.onEvent({
      type: 'status',
      state: 'listening',
      detail: INTERRUPTED_DETAIL,
    })
  }
  function emitReady() {
    if (closed || readySent) return
    readySent = true
    callbacks.onEvent({
      type: 'session.ready',
      session_id: `local-sim-${templateId}`,
      mode: 'simulate',
      template_id: templateId,
      voice: script.voice,
      model: FALLBACK_VOICE_CONFIG.model,
      sample_rate_hz: FALLBACK_VOICE_CONFIG.sample_rate_hz,
    })
  }

  function schedule(delayMs: number, fn: () => void) {
    const id = setTimeout(() => {
      timers.delete(id)
      if (!closed) fn()
    }, delayMs)
    timers.add(id)
  }

  function clearScheduled() {
    for (const id of timers) clearTimeout(id)
    timers.clear()
  }

  function runScenario() {
    emitReady()
    clearScheduled()
    const userItemId = `sim-user-${turnCounter}`
    const assistantItemId = `sim-asst-${turnCounter}`
    turnCounter++

    let cursor = stepMs
    schedule(cursor, () => {
      callbacks.onEvent({
        type: 'status',
        state: 'listening',
        detail: 'Playing demo caller turn…',
      })
      callbacks.onEvent({
        type: 'transcript.user',
        item_id: userItemId,
        text: profile.sample_utterances[0],
        final: true,
      })
    })

    for (const tool of script.tools) {
      cursor += stepMs
      schedule(cursor, () => {
        callbacks.onEvent({
          type: 'status',
          state: 'calling_tool',
          detail: `Running ${tool.name}…`,
        })
        callbacks.onEvent({
          type: 'tool.start',
          call_id: tool.call_id,
          name: tool.name,
          arguments: tool.arguments,
        })
      })
      cursor += stepMs
      schedule(cursor, () => {
        callbacks.onEvent({
          type: 'tool.receipt',
          call_id: tool.call_id,
          name: tool.name,
          arguments: tool.arguments,
          output: tool.output,
          status: 'ok',
        })
      })
    }

    cursor += stepMs
    schedule(cursor, () => {
      callbacks.onEvent({
        type: 'status',
        state: 'speaking',
        detail: 'Speaking grounded response',
      })
    })

    let assembled = ''
    for (const chunk of script.assistantChunks) {
      cursor += stepMs
      assembled += chunk
      const delta = chunk
      schedule(cursor, () => {
        callbacks.onEvent({
          type: 'transcript.assistant.delta',
          item_id: assistantItemId,
          delta,
        })
      })
    }

    const finalText = assembled
    cursor += stepMs
    schedule(cursor, () => {
      callbacks.onEvent({
        type: 'transcript.assistant.done',
        item_id: assistantItemId,
        text: finalText,
      })
      callbacks.onEvent({
        type: 'handoff.draft',
        title: script.draft.title,
        text: script.draft.text,
      })
      totalInput += script.tokens.input
      totalOutput += script.tokens.output
      totalElapsed += script.tokens.elapsed_ms
      callbacks.onEvent({
        type: 'meter.update',
        input_tokens: totalInput,
        output_tokens: totalOutput,
        cached_tokens: script.tokens.cached,
        elapsed_ms: totalElapsed,
      })
      callbacks.onEvent({
        type: 'status',
        state: 'idle',
        detail: 'Demo call finished — type a follow-up or click End call.',
      })
    })
  }

  function runTypedTurn(text: string) {
    emitReady()
    clearScheduled()
    const current = turnCounter++
    const userItemId = `sim-user-${current}`
    const assistantItemId = `sim-asst-${current}`
    const toolCallId = `sim-followup-tool-${current}`

    callbacks.onEvent({
      type: 'transcript.user',
      item_id: userItemId,
      text,
      final: true,
    })
    callbacks.onEvent({
      type: 'status',
      state: 'calling_tool',
      detail: 'Checking reference…',
    })

    schedule(stepMs, () => {
      callbacks.onEvent({
        type: 'tool.start',
        call_id: toolCallId,
        name: 'verify_spoken_followup',
        arguments: { template_id: templateId, query: text },
      })
    })

    schedule(stepMs * 2, () => {
      callbacks.onEvent({
        type: 'tool.receipt',
        call_id: toolCallId,
        name: 'verify_spoken_followup',
        arguments: { template_id: templateId, query: text },
        output: {
          simulated: true,
          human_confirmation_required: true,
          guidance: 'Checked in local preview.',
        },
        status: 'ok',
      })
      callbacks.onEvent({
        type: 'status',
        state: 'speaking',
        detail: 'Replying in walkthrough',
      })
    })

    const reply = `Checked "${text}" in local preview. No external systems were contacted; review and copy the unsent draft before taking action.`
    schedule(stepMs * 3, () => {
      callbacks.onEvent({
        type: 'transcript.assistant.delta',
        item_id: assistantItemId,
        delta: reply,
      })
    })
    schedule(stepMs * 4, () => {
      callbacks.onEvent({
        type: 'transcript.assistant.done',
        item_id: assistantItemId,
        text: reply,
      })
      totalInput += 190
      totalOutput += 95
      totalElapsed += 420
      callbacks.onEvent({
        type: 'meter.update',
        input_tokens: totalInput,
        output_tokens: totalOutput,
        cached_tokens: script.tokens.cached,
        elapsed_ms: totalElapsed,
      })
      callbacks.onEvent({
        type: 'status',
        state: 'idle',
        detail: 'Ready for another spoken turn',
      })
    })
  }

  queueMicrotask(emitReady)

  return {
    transport: 'local-simulator',
    send(message: VoiceClientMessage) {
      if (closed) return
      if (message.type === 'simulate.scenario') {
        runScenario()
      } else if (message.type === 'text.send') {
        runTypedTurn(message.text)
      } else if (message.type === 'response.cancel') {
        interrupt()
      } else if (message.type === 'session.close') {
        clearScheduled()
        closed = true
        callbacks.onClose('closed')
      }
    },
    close() {
      if (closed) return
      clearScheduled()
      closed = true
      callbacks.onClose('closed')
    },
  }
}

export function connectVoiceSession(options: {
  templateId: string
  mode: VoiceMode
  useLocalSimulator?: boolean
  callbacks: VoiceConnectionCallbacks
  webSocketFactory?: (url: string) => WebSocket
}): VoiceSessionConnection {
  if (options.mode === 'simulate' && options.useLocalSimulator) {
    return createLocalVoiceSimulator(options.templateId, options.callbacks)
  }

  const url = buildVoiceWebSocketUrl(options.templateId, options.mode)
  const createSocket =
    options.webSocketFactory ?? ((u: string) => new WebSocket(u))
  let socket: WebSocket | null = null
  let fallbackSim: VoiceSessionConnection | null = null
  let opened = false
  let closedByUser = false
  const pending: VoiceClientMessage[] = []

  try {
    socket = createSocket(url)
  } catch {
    if (options.mode === 'simulate') {
      return createLocalVoiceSimulator(options.templateId, options.callbacks)
    }
    options.callbacks.onEvent({
      type: 'error',
      code: 'connection_failed',
      message: 'Could not open a WebSocket connection for Voice Live.',
    })
    options.callbacks.onClose('connection_failed')
    return {
      transport: 'websocket',
      send() {},
      close() {},
    }
  }

  const switchToFallback = () => {
    if (fallbackSim || closedByUser) return
    socket = null
    fallbackSim = createLocalVoiceSimulator(
      options.templateId,
      options.callbacks,
    )
    const queued = pending.splice(0, pending.length)
    for (const msg of queued) fallbackSim.send(msg)
  }

  socket.onopen = () => {
    opened = true
    const queued = pending.splice(0, pending.length)
    for (const msg of queued) {
      socket?.send(serializeVoiceClientMessage(msg))
    }
  }

  socket.onmessage = (event: MessageEvent) => {
    if (typeof event.data !== 'string') return
    const parsed = parseVoiceServerEvent(event.data)
    if (parsed) options.callbacks.onEvent(parsed)
  }

  socket.onerror = () => {
    if (!opened && options.mode === 'simulate') {
      switchToFallback()
      return
    }
    if (!closedByUser) {
      options.callbacks.onEvent({
        type: 'error',
        code: 'connection_error',
        message:
          'Voice session connection interrupted. Check backend availability or try a practice call.',
      })
    }
  }

  socket.onclose = () => {
    if (fallbackSim) return
    if (!opened && options.mode === 'simulate' && !closedByUser) {
      switchToFallback()
      return
    }
    if (!closedByUser) {
      options.callbacks.onClose('disconnected')
    }
  }

  return {
    get transport() {
      return fallbackSim ? 'local-simulator' : 'websocket'
    },
    send(message: VoiceClientMessage) {
      if (fallbackSim) {
        fallbackSim.send(message)
        return
      }
      if (!socket || closedByUser) return
      if (socket.readyState === WebSocket.OPEN) {
        socket.send(serializeVoiceClientMessage(message))
      } else if (socket.readyState === WebSocket.CONNECTING) {
        pending.push(message)
      }
    },
    close() {
      closedByUser = true
      if (fallbackSim) {
        fallbackSim.close()
        return
      }
      if (socket) {
        if (socket.readyState === WebSocket.OPEN) {
          try {
            socket.send(serializeVoiceClientMessage({ type: 'session.close' }))
          } catch {
            // Ignore send errors while tearing down.
          }
        }
        try {
          socket.close()
        } catch {
          // Ignore close errors.
        }
        socket = null
      }
      options.callbacks.onClose('closed')
    },
  }
}
