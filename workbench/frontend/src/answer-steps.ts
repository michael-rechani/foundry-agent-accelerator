import type { Receipt, Turn } from './conversation-types'
import { isLinkedAgentId, isLinkedRuntime } from './foundry-links.ts'
import { formatTurnTimings, parseTurnTimings } from './performance-stats.ts'

export type ReceiptState = 'verified' | 'unverified' | 'stored'

// Stored history is never reverified, so it can't claim live verification.
export function receiptState(turn: Turn, receipt: Receipt): ReceiptState {
  if (turn.stored) return 'stored'
  return receipt.verified ? 'verified' : 'unverified'
}

export function isCoordinatedMultiTurn(turn: Turn): boolean {
  return turn.result.routing?.action === 'multi'
}

export function usesLinkedAgent(turn: Turn): boolean {
  // A multi-agent reply names Auto-Route itself, not the individual runtimes.
  return (
    isLinkedRuntime(turn.result.agent) ||
    !!turn.result.routing?.target_agent_ids?.some(isLinkedAgentId)
  )
}

// A receipt is a handoff only when it names another agent. Created agents
// bind local tools to their own runtime name, and coordinated multi-specialist
// turns execute each specialist's own local tools directly rather than handing off.
export function isHandoff(turn: Turn, receipt: Receipt) {
  if (isCoordinatedMultiTurn(turn)) return false
  return Boolean(receipt.agent) && receipt.agent !== turn.result.agent
}

const acronyms: Record<string, string> = {
  sla: 'SLA',
  pm: 'PM',
  loto: 'LOTO',
  ppe: 'PPE',
  po: 'PO',
  erp: 'ERP',
  api: 'API',
  id: 'ID',
  csm: 'CSM',
  sev: 'SEV',
}

function words(name: string) {
  return name
    .replace(/-[0-9a-f]{4,}$/i, '')
    .split(/[_\-\s]+/)
    .filter((word) => word && word.toLowerCase() !== 'demo')
    .map((word) => word.toLowerCase())
}

function formatWords(list: string[]) {
  return list.map((word) => acronyms[word] ?? word).join(' ')
}

const lookupVerbs = new Set([
  'lookup',
  'get',
  'read',
  'fetch',
  'search',
  'find',
])
const checkVerbs = new Set(['check', 'inspect', 'review', 'verify'])

function specialistLabel(
  agent: string,
  agentLabels: Record<string, string>,
): string {
  const known = agentLabels[agent]
  if (known) return known
  const text = formatWords(words(agent))
  return `${text.charAt(0).toUpperCase()}${text.slice(1)}`
}

function toolActionLabel(tool: string): string {
  const [verb, ...rest] = words(tool)
  const object = formatWords(rest)
  if (verb && object && lookupVerbs.has(verb)) return `Checked ${object}`
  if (verb && object && checkVerbs.has(verb)) return `Reviewed ${object}`
  if (verb === 'calculate' && object) return `Calculated ${object}`
  return `Used ${formatWords([verb, ...rest].filter(Boolean))}`
}

// Plain wording is derived only from the recorded tool or agent name.
export function plainStep(
  turn: Turn,
  receipt: Receipt,
  agentLabels: Record<string, string> = {},
) {
  if (isHandoff(turn, receipt)) {
    return `Asked ${specialistLabel(receipt.agent as string, agentLabels)}`
  }
  const action = toolActionLabel(receipt.tool)
  if (isCoordinatedMultiTurn(turn) && receipt.agent) {
    return `${specialistLabel(receipt.agent, agentLabels)} \u00b7 ${action}`
  }
  return action
}

// Live progress phrasing while a tool or specialist call is running mid-stream.
export function liveToolLabel(tool: string) {
  const [verb, ...rest] = words(tool)
  const object = formatWords(rest)
  if (verb && object && lookupVerbs.has(verb)) return `Checking ${object}…`
  if (verb && object && checkVerbs.has(verb)) return `Reviewing ${object}…`
  if (verb === 'calculate' && object) return `Running ${object}…`
  if (verb) return `Running ${formatWords([verb, ...rest])}…`
  return 'Running a lookup…'
}

// A short "Asked Intake, Reviewer" line for the answer heading, or '' when the
// answer used no other agents. Coordinated multi-specialist turns already show
// their specialists in the routing pill, so they omit the redundant line.
export function askedLine(
  turn: Turn,
  agentLabels: Record<string, string> = {},
  limit = 2,
) {
  if (isCoordinatedMultiTurn(turn)) return ''
  const names = [
    ...new Set(
      turn.result.receipts
        .filter((receipt) => isHandoff(turn, receipt))
        .map((receipt) => {
          const agent = receipt.agent as string
          const text = words(agent).join(' ')
          return (
            agentLabels[agent] ||
            `${text.charAt(0).toUpperCase()}${text.slice(1)}`
          )
        }),
    ),
  ]
  if (!names.length) return ''
  const more = names.length - limit
  return `Asked ${names.slice(0, limit).join(', ')}${more > 0 ? ` +${more} more` : ''}`
}

function coordinatedSpecialistCount(turn: Turn): number {
  const routing = turn.result.routing
  if (!routing || routing.action !== 'multi') return 0
  if (routing.target_agent_ids?.length) return routing.target_agent_ids.length
  if (routing.target_labels?.length) return routing.target_labels.length
  const distinct = new Set(
    turn.result.receipts
      .map((receipt) => receipt.agent)
      .filter((agent): agent is string => Boolean(agent)),
  )
  return distinct.size || 2
}

export function stepsSummary(turn: Turn) {
  const multi = isCoordinatedMultiTurn(turn)
  const handoffs = turn.result.receipts.filter((receipt) =>
    isHandoff(turn, receipt),
  ).length
  const toolCalls = turn.result.receipts.filter(
    (receipt) => !isHandoff(turn, receipt),
  )
  const calculations = toolCalls.filter(
    (receipt) => words(receipt.tool)[0] === 'calculate',
  ).length
  const tools = toolCalls.length - calculations
  const parts = []
  if (multi) {
    const count = coordinatedSpecialistCount(turn)
    parts.push(
      count === 1
        ? 'coordinated 1 specialist'
        : `coordinated ${count} specialists`,
    )
  } else if (handoffs) {
    parts.push(
      handoffs === 1 ? 'asked another agent' : `asked ${handoffs} other agents`,
    )
  }
  if (tools) parts.push(tools === 1 ? 'used 1 lookup' : `used ${tools} lookups`)
  if (calculations)
    parts.push(
      calculations === 1
        ? 'ran 1 calculation'
        : `ran ${calculations} calculations`,
    )
  if (!parts.length)
    return usesLinkedAgent(turn)
      ? 'Linked Foundry agent replied'
      : 'Answered directly'
  const text =
    parts.length <= 2
      ? parts.join(' and ')
      : `${parts.slice(0, -1).join(', ')}, and ${parts[parts.length - 1]}`
  return text.charAt(0).toUpperCase() + text.slice(1)
}

// Single-line folded summary displayed above a completed assistant reply.
export function turnActivitySummary(turn: Turn) {
  const seconds = Math.max(0, turn.result.elapsed_ms || 0) / 1000
  const parts = [`Worked for ${seconds.toFixed(1)}s`, stepsSummary(turn)]
  const earlier = turn.earlier?.length ?? 0
  if (earlier) {
    parts.push(`${earlier} earlier ${earlier === 1 ? 'answer' : 'answers'}`)
  }
  return parts.join(' \u00b7 ')
}

// Compact per-stage timing breakdown shown inside the expanded activity drawer.
export function turnTimingsSummary(turn: Turn): string | null {
  return formatTurnTimings(parseTurnTimings(turn.result.timings), {
    includeSlowest: true,
  })
}
