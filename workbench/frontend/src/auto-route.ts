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
  return (
    value === undefined ||
    (isRecord(value) &&
      typeof value.enabled === 'boolean' &&
      typeof value.id === 'string' &&
      value.id.trim().length > 0 &&
      typeof value.label === 'string' &&
      value.label.trim().length > 0 &&
      Array.isArray(value.targets) &&
      value.targets.every(
        (target) => typeof target === 'string' && agentIds.has(target),
      ) &&
      (!value.enabled || value.targets.length >= 2))
  )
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

export function parseRoutingStatus(
  parsed: Record<string, unknown>,
): RoutingStatus | null {
  if (parsed.phase === 'routing') {
    const detail =
      typeof parsed.detail === 'string' && parsed.detail.trim()
        ? parsed.detail.trim()
        : 'Choosing the right specialist…'
    return { phase: 'routing', detail }
  }
  if (
    parsed.phase === 'routed' &&
    typeof parsed.agent_id === 'string' &&
    parsed.agent_id.trim().length > 0 &&
    typeof parsed.agent_label === 'string' &&
    parsed.agent_label.trim().length > 0 &&
    typeof parsed.fallback === 'boolean'
  ) {
    const elapsed =
      typeof parsed.elapsed_ms === 'number' &&
      Number.isFinite(parsed.elapsed_ms) &&
      parsed.elapsed_ms >= 0
        ? Math.round(parsed.elapsed_ms)
        : 0
    return {
      phase: 'routed',
      agent_id: parsed.agent_id,
      agent_label: parsed.agent_label,
      fallback: parsed.fallback,
      elapsed_ms: elapsed,
    }
  }
  return null
}

export function parseRoutingInfo(value: unknown): RoutingInfo | undefined {
  if (!isRecord(value)) return undefined
  if (
    value.mode !== 'auto' ||
    typeof value.target_agent_id !== 'string' ||
    !value.target_agent_id.trim() ||
    typeof value.target_label !== 'string' ||
    !value.target_label.trim() ||
    typeof value.fallback !== 'boolean' ||
    typeof value.triage_ms !== 'number' ||
    !Number.isFinite(value.triage_ms) ||
    value.triage_ms < 0
  ) {
    return undefined
  }
  return {
    mode: 'auto',
    target_agent_id: value.target_agent_id,
    target_label: value.target_label,
    fallback: value.fallback,
    triage_ms: Math.round(value.triage_ms),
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
