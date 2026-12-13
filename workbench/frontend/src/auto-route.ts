// Auto-route configuration, SSE status parsing, and turn routing metadata.
// Uses erasable TypeScript only so `node --test` can import it directly.

import type { Agent, AutoRouteCapability, Config } from './workspace-config.ts'

export const AUTO_AGENT_ID = 'auto'
export const AUTO_ROUTE_DESCRIPTION =
  'Picks the best specialist for your question automatically.'

export type AutoRouteStarter = {
  label: string
  text: string
  requires: readonly string[]
  multi?: boolean
}

export const AUTO_ROUTE_STARTERS: readonly AutoRouteStarter[] = [
  {
    label: 'Cross-team: outage + billing',
    text: 'Review an urgent outage escalation and a billing dispute together.\n\n- Support: Northwind Logistics export EXP-902 stuck since 2027-05-14 02:00 UTC (now 2027-05-14 06:15 UTC)—check plan, priority handoff, and credit rules.\n- Billing: Riverside Community Center disputes a $250 uncontracted express fee on statement #STMT-4418 (ACCT-BILL-501)—check agreement and approvals.',
    requires: ['customer-support-escalation', 'finance-contract-control'],
    multi: true,
  },
  {
    label: 'Check a bulk order quote',
    text: 'Check the itemized quote, bulk discount, shipping, and required approvals for 45 Ergonomic Office Chairs (CAT-DEMO-101) under an $18,000 department budget. We have 1 vendor quote so far and have not confirmed tax-exempt status.',
    requires: ['purchasing-order-assistant'],
  },
  {
    label: 'Summarize a vendor memo',
    text: 'Summarize this vendor memo with exact source citations and flag any missing fields.\n\nVendor Memo VM-2027-14 — Harborline Data Services:\n- Renewal date: 2027-09-30 (annual term; updated fee schedule not attached).\n- Security addendum: still open pending confirmation of the SOC 2 report date and authorized signer.\n- Contact owner: not listed in this memo.',
    requires: ['document-intake'],
  },
]

export function autoRouteStarters(config: Config | null): AutoRouteStarter[] {
  const auto = config?.auto_route
  if (!config || !auto?.enabled) return []
  const visibleIds = new Set(config.agents.map((item) => item.id))
  const targetIds = new Set(auto.targets.filter((id) => visibleIds.has(id)))
  if (targetIds.size < 2) return []
  return AUTO_ROUTE_STARTERS.filter((starter) =>
    starter.requires.every((id) => targetIds.has(id)),
  )
}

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
        'A direct answer from the best matching specialist, a coordinated multi-specialist review when a request spans domains, or a clarifying question when the intent is ambiguous.',
      limits:
        'Only routes to visible standalone specialists in this Lab. Ambiguous requests ask a clarifying question instead of guessing; triage outages fall back safely without losing your turn.',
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
  if (status.phase === 'routing') return 'Finding the right specialist…'
  if (status.action === 'clarify') return 'Asking a clarifying question…'
  if (status.action === 'multi') return `Consulting ${status.agent_label}…`
  return status.fallback
    ? `Handing off to ${status.agent_label}…`
    : `Routing to ${status.agent_label}…`
}

export function routingPillText(routing: RoutingInfo): string {
  if (routing.action === 'clarify') return 'Asked for clarification'
  if (routing.action === 'multi') return `Coordinated: ${routing.target_label}`
  return routing.fallback
    ? `Handed off to ${routing.target_label}`
    : `Routed to ${routing.target_label}`
}
