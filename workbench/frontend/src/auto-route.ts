// Auto-route configuration, SSE status parsing, and turn routing metadata.
// Uses erasable TypeScript only so `node --test` can import it directly.

import type { Agent, AutoRouteCapability, Config } from './workspace-config.ts'

export const AUTO_AGENT_ID = 'auto'
export const AUTO_ROUTE_DESCRIPTION =
  'Automatically sends your request straight to the right specialist without an extra coordinator hop.'

export function validAutoRoute(
  value: unknown,
  agentIds: Set<string>,
): value is AutoRouteCapability | undefined {
  if (value === undefined) return true
  if (!isRecord(value)) return false
  const enabled = own(value, 'enabled')
  const id = own(value, 'id')
  const label = own(value, 'label')
  const targets = own(value, 'targets')
  if (
    typeof enabled !== 'boolean' ||
    typeof id !== 'string' ||
    id.trim().length === 0 ||
    typeof label !== 'string' ||
    label.trim().length === 0 ||
    !Array.isArray(targets) ||
    !targets.every(
      (target) => typeof target === 'string' && agentIds.has(target),
    )
  ) {
    return false
  }
  return !enabled || new Set(targets).size >= 2
}

export type RoutingInfo = {
  mode: 'auto'
  target_agent_id: string
  target_label: string
  fallback: boolean
  triage_ms: number
}

export type RoutingStatus =
  | {
      phase: 'routing'
      detail: string
    }
  | {
      phase: 'routed'
      agent_id: string
      agent_label: string
      fallback: boolean
      elapsed_ms: number
    }

function isRecord(value: unknown): value is Record<string, unknown> {
  return !!value && typeof value === 'object' && !Array.isArray(value)
}

function own(record: Record<string, unknown>, key: string): unknown {
  return Object.prototype.hasOwnProperty.call(record, key)
    ? record[key]
    : undefined
}

export function isAutoRouteId(id: string | undefined): boolean {
  return id === AUTO_AGENT_ID
}

export function buildAutoRouteAgent(config: Config | null): Agent | undefined {
  const auto = config?.auto_route
  if (!config || !auto?.enabled) return undefined
  const targetSet = new Set(auto.targets)
  const specialists = config.agents.filter((item) => targetSet.has(item.id))
  if (specialists.length < 2) return undefined

  const prompts: { label: string; text: string }[] = []
  const seenLabels = new Set<string>()
  for (const specialist of specialists) {
    for (const prompt of specialist.prompts) {
      if (seenLabels.has(prompt.label)) continue
      seenLabels.add(prompt.label)
      prompts.push(prompt)
      if (prompts.length >= 4) break
    }
    if (prompts.length >= 4) break
  }

  const specialistNames = specialists.map((item) => item.label).join(', ')
  return {
    id: auto.id,
    label: auto.label,
    category: 'Automatic specialist routing',
    description: AUTO_ROUTE_DESCRIPTION,
    agent: auto.id,
    tools: {},
    prompts,
    guidance: {
      input:
        'Describe your task and paste your document, checklist, or case notes.',
      output:
        'A direct answer from the best matching specialist, or a coordinated handoff when a request spans multiple specialists.',
      limits:
        'Only routes to visible standalone specialists in this Lab. Ambiguous or multi-specialist requests fall back safely without losing your turn.',
      delegation: `Inspects a short leading excerpt of your message to dispatch straight to ${specialistNames} without an extra coordinator hop.`,
      configuration:
        'Controlled by the visible standalone specialists in the Lab catalog and the Container Apps intent router.',
    },
  }
}

export function parseRoutingStatus(parsed: unknown): RoutingStatus | null {
  if (!isRecord(parsed)) return null
  const phase = own(parsed, 'phase')
  if (phase === 'routing') {
    const rawDetail = own(parsed, 'detail')
    const detail =
      typeof rawDetail === 'string' && rawDetail.trim()
        ? rawDetail.trim()
        : 'Choosing the right specialist…'
    return { phase: 'routing', detail }
  }
  const agentId = own(parsed, 'agent_id')
  const agentLabel = own(parsed, 'agent_label')
  const fallback = own(parsed, 'fallback')
  if (
    phase === 'routed' &&
    typeof agentId === 'string' &&
    agentId.trim().length > 0 &&
    typeof agentLabel === 'string' &&
    agentLabel.trim().length > 0 &&
    typeof fallback === 'boolean'
  ) {
    const rawElapsed = own(parsed, 'elapsed_ms')
    const elapsed =
      typeof rawElapsed === 'number' &&
      Number.isFinite(rawElapsed) &&
      rawElapsed >= 0
        ? Math.round(rawElapsed)
        : 0
    return {
      phase: 'routed',
      agent_id: agentId.trim(),
      agent_label: agentLabel.trim(),
      fallback,
      elapsed_ms: elapsed,
    }
  }
  return null
}

export function parseRoutingInfo(value: unknown): RoutingInfo | undefined {
  if (!isRecord(value)) return undefined
  const mode = own(value, 'mode')
  const targetAgentId = own(value, 'target_agent_id')
  const targetLabel = own(value, 'target_label')
  const fallback = own(value, 'fallback')
  const triageMs = own(value, 'triage_ms')
  if (
    mode !== 'auto' ||
    typeof targetAgentId !== 'string' ||
    !targetAgentId.trim() ||
    typeof targetLabel !== 'string' ||
    !targetLabel.trim() ||
    typeof fallback !== 'boolean' ||
    typeof triageMs !== 'number' ||
    !Number.isFinite(triageMs) ||
    triageMs < 0
  ) {
    return undefined
  }
  return {
    mode: 'auto',
    target_agent_id: targetAgentId.trim(),
    target_label: targetLabel.trim(),
    fallback,
    triage_ms: Math.round(triageMs),
  }
}

export function routingStatusLabel(status: RoutingStatus): string {
  if (status.phase === 'routing') return 'Choosing the right specialist…'
  return status.fallback
    ? `Handed off to ${status.agent_label}`
    : `Routed directly to ${status.agent_label}`
}

export function routingPillText(routing: RoutingInfo): string {
  return routing.fallback
    ? `Handed off to ${routing.target_label}`
    : `Routed directly to ${routing.target_label}`
}
