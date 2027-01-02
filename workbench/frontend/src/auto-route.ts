// Auto-route configuration, SSE status parsing, and turn routing metadata.
// Uses erasable TypeScript only so `node --test` can import it directly.

import { clarifyFollowUps } from './follow-ups.ts'
import { isLinkedAgentId } from './foundry-links.ts'
import type {
  Agent,
  AutoRouteCapability,
  Config,
  LinkedAgent,
} from './workspace-config.ts'

export const AUTO_AGENT_ID = 'auto'
export const AUTO_ROUTE_DESCRIPTION =
  'Let the Lab choose one or more agents when your question needs a specialist.'

export type AutoRouteAgent = Agent & { routingExample: string }

// Keep both tasks in the short excerpt the router sees, before any case notes.
const exampleTasks = new Map([
  [
    'customer-support-escalation',
    'Draft a reply to Northwind Logistics about ticket #8841. Their export is stuck and they want a $750 credit.',
  ],
  [
    'finance-contract-control',
    'Check the overcharge on Riverside Community Center statement #STMT-4418. We billed $1,500 a month for three months instead of $1,200.',
  ],
  [
    'document-intake',
    'Extract the owner and deadline from this meeting note: Priya will review the renewal by May 14.',
  ],
  [
    'purchasing-order-assistant',
    'Check the price and approvals for 45 Ergonomic Office Chairs for Facilities with an $8,500 budget.',
  ],
])

export function validAutoRoute(
  value: unknown,
  agentIds: Set<string>,
  links: LinkedAgent[] = [],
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
    ) ||
    links.some(
      (link) =>
        targets.includes(link.id) !== (enabled && link.include_in_auto_route),
    )
  ) {
    return false
  }
  return !enabled || new Set(targets).size >= 2
}

export type RoutingAction = 'direct' | 'multi' | 'clarify' | 'fallback'

export type RoutingInfo = {
  mode: 'auto'
  action?: RoutingAction
  target_agent_id: string
  target_label: string
  target_agent_ids?: string[]
  target_labels?: string[]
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
      action?: RoutingAction
      agent_id: string
      agent_label: string
      agent_ids?: string[]
      agent_labels?: string[]
      fallback: boolean
      elapsed_ms: number
    }

function parseRoutingAction(value: unknown): RoutingAction | undefined {
  return value === 'direct' ||
    value === 'multi' ||
    value === 'clarify' ||
    value === 'fallback'
    ? value
    : undefined
}

function parseNonEmptyStringList(value: unknown): string[] | undefined {
  if (!Array.isArray(value)) return undefined
  const items = value
    .filter((item): item is string => typeof item === 'string')
    .map((item) => item.trim())
    .filter((item) => item.length > 0)
  return items.length >= 2 ? items : undefined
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

export function buildAutoRouteAgent(
  config: Config | null,
  agents = config?.agents ?? [],
): AutoRouteAgent | undefined {
  const auto = config?.auto_route
  if (!config || !auto?.enabled || !isAutoRouteId(auto.id)) return undefined
  const targetSet = new Set(auto.targets)
  const specialists = agents.filter((item) => targetSet.has(item.id))
  if (specialists.length < 2 || specialists.length !== targetSet.size)
    return undefined

  const builtIns = specialists.filter(
    (item) => !item.id.startsWith('created-') && !isLinkedAgentId(item.id),
  )
  const routingExample = builtIns
    .map((item) => exampleTasks.get(item.id))
    .filter(Boolean)
    .slice(0, 2)
    .join('\n\n')
  const specialistNames = specialists.map((item) => item.label).join(', ')
  return {
    id: auto.id,
    label: 'Auto-Route',
    category: 'Automatic specialist routing',
    description: AUTO_ROUTE_DESCRIPTION,
    agent: auto.id,
    tools: {},
    prompts: clarifyFollowUps(builtIns),
    routingExample:
      routingExample ||
      specialists.flatMap((item) => item.prompts).find((p) => p.text.trim())
        ?.text ||
      'How does Auto-Route choose an agent for my question?',
    guidance: {
      input: 'Say hello, ask how routing works, or describe a task.',
      output:
        'A chat reply, a question about missing details, or an answer that names the agents who helped.',
      limits:
        'Only routes to enabled standalone specialists in this Lab. Ambiguous requests ask a clarifying question instead of guessing; triage outages fall back to an enabled specialist.',
      delegation: `Inspects a short leading excerpt of your message to dispatch straight to ${specialistNames} without an extra coordinator hop.`,
      configuration:
        'Enable or disable specialists for Chat and Auto-Route under Browse agents.',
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
    const action = parseRoutingAction(own(parsed, 'action'))
    const agentIds = parseNonEmptyStringList(own(parsed, 'agent_ids'))
    const agentLabels = parseNonEmptyStringList(own(parsed, 'agent_labels'))
    return {
      phase: 'routed',
      ...(action ? { action } : {}),
      agent_id: agentId.trim(),
      agent_label: agentLabel.trim(),
      ...(agentIds ? { agent_ids: agentIds } : {}),
      ...(agentLabels ? { agent_labels: agentLabels } : {}),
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
  const action = parseRoutingAction(own(value, 'action'))
  const targetAgentIds = parseNonEmptyStringList(own(value, 'target_agent_ids'))
  const targetLabels = parseNonEmptyStringList(own(value, 'target_labels'))
  return {
    mode: 'auto',
    ...(action ? { action } : {}),
    target_agent_id: targetAgentId.trim(),
    target_label: targetLabel.trim(),
    ...(targetAgentIds ? { target_agent_ids: targetAgentIds } : {}),
    ...(targetLabels ? { target_labels: targetLabels } : {}),
    fallback,
    triage_ms: Math.round(triageMs),
  }
}

export function routingStatusLabel(status: RoutingStatus): string {
  if (status.phase === 'routing') return 'Reading your message…'
  if (status.action === 'clarify') return 'Replying in chat…'
  if (status.action === 'multi') return `Consulting ${status.agent_label}…`
  return status.fallback
    ? `Fallback: ${status.agent_label}…`
    : `Routing to ${status.agent_label}…`
}

export function routingPillText(routing: RoutingInfo): string {
  if (routing.action === 'clarify') return 'No specialist called'
  if (routing.action === 'multi') return `Coordinated: ${routing.target_label}`
  return routing.fallback
    ? `Fallback: ${routing.target_label}`
    : `Routed to ${routing.target_label}`
}
