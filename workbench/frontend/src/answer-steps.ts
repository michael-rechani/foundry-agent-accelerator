import type { Receipt, Turn } from './conversation-types'

export type ReceiptState = 'verified' | 'unverified' | 'stored'

// Stored history is never reverified, so it can't claim live verification.
export function receiptState(turn: Turn, receipt: Receipt): ReceiptState {
  if (turn.stored) return 'stored'
  return receipt.verified ? 'verified' : 'unverified'
}

// A receipt is a handoff only when it names another agent. Created agents
// bind local tools to their own runtime name; those are tool calls.
export function isHandoff(turn: Turn, receipt: Receipt) {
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

// Plain wording is derived only from the recorded tool or agent name.
export function plainStep(
  turn: Turn,
  receipt: Receipt,
  agentLabels: Record<string, string> = {},
) {
  if (isHandoff(turn, receipt)) {
    const agent = receipt.agent as string
    const name = agentLabels[agent]
    if (name) return `Asked ${name}`
    const text = formatWords(words(agent))
    return `Asked ${text.charAt(0).toUpperCase()}${text.slice(1)}`
  }
  const [verb, ...rest] = words(receipt.tool)
  const object = formatWords(rest)
  if (verb && object && lookupVerbs.has(verb)) return `Checked ${object}`
  if (verb && object && checkVerbs.has(verb)) return `Reviewed ${object}`
  if (verb === 'calculate' && object) return `Calculated ${object}`
  return `Used ${formatWords([verb, ...rest].filter(Boolean))}`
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
// answer used no other agents. Long lists end in "+N more".
export function askedLine(
  turn: Turn,
  agentLabels: Record<string, string> = {},
  limit = 2,
) {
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

export function stepsSummary(turn: Turn) {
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
  if (handoffs)
    parts.push(
      handoffs === 1 ? 'asked another agent' : `asked ${handoffs} other agents`,
    )
  if (tools) parts.push(tools === 1 ? 'used 1 lookup' : `used ${tools} lookups`)
  if (calculations)
    parts.push(
      calculations === 1
        ? 'ran 1 calculation'
        : `ran ${calculations} calculations`,
    )
  if (!parts.length) return 'Answered directly'
  const text = parts.join(' and ')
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
