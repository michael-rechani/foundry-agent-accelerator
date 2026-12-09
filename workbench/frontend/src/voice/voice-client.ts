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
      "Hi, this is Priya Nair at Northwind Logistics. Our nightly order export has been stuck since 2 a.m. UTC, and we're asking for a $750 credit today.",
      'Does Northwind Logistics already have a workaround on file?',
      'Who needs to sign off on a $750 credit before we reply to the customer?',
    ],
    simulated_script_available: true,
  },
  {
    template_id: 'field-ops-copilot',
    label: 'Operations & Safety',
    voice: 'en-US-Andrew:DragonHDLatestNeural',
    role: 'Safety checks, maintenance & supervisor updates',
    sample_utterances: [
      "I'm at Chilled-Water Pump #4 in Building B — the bearing is reading 182 F. Walk me through shutting off power and safety gear before I open the guard, and draft a note for the supervisor.",
      'What protective gear do I need for 480-volt work on Chilled-Water Pump #4?',
      'Draft a quick update for supervisor Marcus Vance after I confirm power is off on Chilled-Water Pump #4.',
    ],
    simulated_script_available: true,
  },
]

const VOICE_TOOL_LABELS: Record<string, string> = {
  lookup_support_account: 'Checked customer plan',
  lookup_support_ticket: 'Checked support ticket',
  lookup_escalation_policy: 'Checked credit & escalation rules',
  calculate_sla_elapsed: 'Calculated time open',
  lookup_vendor_contract: 'Checked vendor contract',
  lookup_approval_matrix: 'Checked approval rules',
  calculate_control_math: 'Checked invoice totals',
  lookup_field_asset: 'Checked equipment record',
  lookup_safety_checklist: 'Checked safety checklist',
  lookup_safety_procedure: 'Checked safety checklist',
  calculate_inspection_window: 'Checked maintenance schedule',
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

export function humanToolName(toolName: string): string {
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
            : 0,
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
  }
}

export function reduceVoiceEvent(
  state: VoiceSessionState,
  event: VoiceServerEvent,
  timestamp: string,
): VoiceSessionState {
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
            : 'Simulated voice session ready',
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
        duration_ms: event.duration_ms,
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
  callerText: string
  tools: {
    call_id: string
    name: string
    arguments: Record<string, unknown>
    output: Record<string, unknown>
    duration_ms: number
  }[]
  assistantChunks: string[]
  draft: { title: string; text: string }
  tokens: { input: number; output: number; cached: number; elapsed_ms: number }
}

const LOCAL_SCRIPTS: Record<string, SimulatedScript> = {
  'customer-support-escalation': {
    voice: 'en-US-Ava:DragonHDLatestNeural',
    callerText:
      "Hi, this is Priya Nair at Northwind Logistics. Our nightly order export has been stuck since 2 a.m. UTC, and we're asking for a $750 credit today.",
    tools: [
      {
        call_id: 'sim-call-1',
        name: 'lookup_support_account',
        arguments: { account_id: 'Northwind Logistics' },
        output: {
          account_id: 'ACCT-DEMO-4091',
          account: 'Northwind Logistics',
          support_plan: 'Enterprise Premier — 4-hour response target',
          credit_cap_usd: 500,
          renewal_window: 'Next quarter',
          account_manager: 'Dana Brooks',
        },
        duration_ms: 148,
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
        duration_ms: 94,
      },
    ],
    assistantChunks: [
      'I checked Northwind Logistics and our credit rules. ',
      'Their Enterprise Premier plan has a four-hour response target, and with renewal coming up next quarter this goes straight to account manager Dana Brooks. ',
      'Because a $750 credit is over the $500 Support Lead limit, VP Customer Success needs to approve it. ',
      "I've put an unsent draft handoff on the right for your review before anything goes out.",
    ],
    draft: {
      title: 'Team Handoff Draft — Northwind Logistics',
      text: [
        'Customer: Northwind Logistics',
        'Issue: Nightly order export stuck since 02:00 UTC (Enterprise Premier 4-hour target)',
        'Who needs to step in: Renewal risk -> Account Manager Dana Brooks; $750 credit (over $500 limit) -> VP Customer Success',
        'Next step: Unsent draft — review and confirm before sending.',
      ].join('\n'),
    },
    tokens: { input: 612, output: 248, cached: 128, elapsed_ms: 1420 },
  },
  'field-ops-copilot': {
    voice: 'en-US-Andrew:DragonHDLatestNeural',
    callerText:
      "I'm at Chilled-Water Pump #4 in Building B — the bearing is reading 182 F. Walk me through shutting off power and safety gear before I open the guard, and draft a note for the supervisor.",
    tools: [
      {
        call_id: 'sim-field-1',
        name: 'lookup_field_asset',
        arguments: { asset_id: 'Chilled-Water Pump #4' },
        output: {
          asset_id: 'ASSET-DEMO-410',
          name: 'Chilled-Water Pump #4',
          temp_limit_f: 165,
          observed_temp_f: 182,
          maintenance_days_since_service: 102,
          maintenance_overdue_days: 12,
          supervisor: 'Marcus Vance',
        },
        duration_ms: 132,
      },
      {
        call_id: 'sim-field-2',
        name: 'lookup_safety_checklist',
        arguments: { checklist_id: 'default' },
        output: {
          procedure_id: 'PROC-DEMO-LOTO-04',
          breaker_id: 'LOTO-B4-480V',
          safety_gear: [
            'Insulated gloves',
            'Arc-rated face shield',
            'Safety glasses',
            'Steel-toe boots',
          ],
          zero_power_check_required: true,
          stop_work_required: true,
        },
        duration_ms: 116,
      },
    ],
    assistantChunks: [
      'Hold off on opening the guard at Chilled-Water Pump #4. ',
      '182 F is over the 165 F safe limit, and regular maintenance is 12 days overdue at 102 days. ',
      'Shut off and lock the main breaker, confirm power is completely off, and put on your insulated gloves, face shield, safety glasses, and steel-toe boots before anyone inspects the pump. ',
      "I've put an unsent note for supervisor Marcus Vance on the right for your review.",
    ],
    draft: {
      title: 'Supervisor Safety Note — Chilled-Water Pump #4',
      text: [
        'Equipment: Chilled-Water Pump #4 (Building B)',
        'Power shutoff: Main breaker LOTO-B4-480V (personal lock + confirm power is off)',
        'Safety gear: Insulated gloves, arc-rated face shield, safety glasses, steel-toe boots',
        'What we found: Bearing temp 182 F (17 F over the 165 F safe limit); regular service 12 days overdue (102 days).',
        'Next step: Pause work, confirm power is off, and notify supervisor Marcus Vance.',
      ].join('\n'),
    },
    tokens: { input: 584, output: 264, cached: 128, elapsed_ms: 1380 },
  },
}

export function createLocalVoiceSimulator(
  templateId: string,
  callbacks: VoiceConnectionCallbacks,
  options?: { stepMs?: number },
): VoiceSessionConnection {
  const script =
    LOCAL_SCRIPTS[templateId] ?? LOCAL_SCRIPTS['customer-support-escalation']
  const stepMs = options?.stepMs ?? 120
  const timers = new Set<ReturnType<typeof setTimeout>>()
  let closed = false
  let readySent = false
  let turnCounter = 1
  let totalInput = 0
  let totalOutput = 0
  let totalElapsed = 0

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
        text: script.callerText,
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
          duration_ms: tool.duration_ms,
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
        duration_ms: 82,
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
        clearScheduled()
        callbacks.onEvent({ type: 'speech.started' })
        callbacks.onEvent({
          type: 'status',
          state: 'listening',
          detail: 'Interrupted — ready for your next turn',
        })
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
          'Voice session connection interrupted. Check backend availability or try a simulated call.',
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
