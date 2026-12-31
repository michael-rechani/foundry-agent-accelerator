import type { ExperimentReport } from './experiments'

// One name per sample agent, wherever a person reads it. Ids, Foundry agent names and routes keep theirs.
const samples = [
  [
    'Customer Support',
    'customer-support-escalation',
    'customer-support-escalation-agent',
    'Customer support escalation',
  ],
  [
    'Finance & Billing',
    'finance-contract-control',
    'finance-contract-control-agent',
    'Finance and contract control',
  ],
  [
    'Document Assistant',
    'document-intake',
    'document-intake-prompt-agent',
    'Document intake',
  ],
  [
    'Purchasing & Orders',
    'purchasing-order-assistant',
    'purchasing-order-assistant-agent',
    'Purchasing order check',
  ],
]
const byAlias = new Map(
  samples.flatMap(([name, ...aliases]) =>
    [name, ...aliases].map((alias) => [alias, name]),
  ),
)

export const sampleName = (text: string) => byAlias.get(text)

// Saved reports name a few groups of agents by id only.
const groups = new Map([
  ['agent-library', 'Agent library'],
  ['hosted-flagship-agents', 'Hosted agents'],
  ['support-triage', 'Support triage'],
])

export const isAgentGroup = (id: string) => groups.has(id)

// What experiment_compare.py adds to tell two compared runs of one name apart.
const runSuffix = / · \d{4}-\d{2}-\d{2} \d{2}:\d{2}(?: \(\d+\))?$/

// An agent's name from its label or id: "foundry:document-intake-prompt-agent@2" is "Document Assistant v2".
// "endpoint:contoso" is "Customer endpoint: contoso". A person's own agent keeps its own name.
export function agentDisplayName(text: string): string {
  const suffix = runSuffix.exec(text)?.[0] ?? ''
  const [, name, version] =
    /^(?:foundry:)?(.+?)(?:@(\d+))?$/.exec(
      text.slice(0, text.length - suffix.length),
    ) ?? []
  if (!name) return text
  const shown =
    sampleName(name) ??
    groups.get(name) ??
    name.replace(/^endpoint:/, 'Customer endpoint: ')
  return `${version ? `${shown} v${version}` : shown}${suffix}`
}

const inFoundry = (agent: string) =>
  agent.startsWith('foundry:') || /@\d+$/.test(agent)

// The quiet tag that tells the Lab copy from the Foundry copy, only where one list holds both.
export function placeTags(agents: string[]) {
  const base = (agent: string) => agentDisplayName(agent.replace(/@\d+$/, ''))
  const places = new Map<string, Set<boolean>>()
  for (const agent of agents)
    places.set(
      base(agent),
      (places.get(base(agent)) ?? new Set()).add(inFoundry(agent)),
    )
  return (agent: string) => {
    if (places.get(base(agent))?.size !== 2) return null
    if (!inFoundry(agent)) return 'Runs in the Lab'
    const version = /@(\d+)$/.exec(agent)?.[1]
    return version ? `In your Foundry · v${version}` : 'In your Foundry'
  }
}

// "Document intake sample" is the sample suite of an agent; any other suite keeps its name.
export const suiteDisplayName = (name: string) =>
  name.replace(/^(.+?)(?= sample\b)/, (match) => sampleName(match) ?? match)

const builtInSets: Record<string, string> = {
  standard: 'Standard checks',
  safety: 'Safety checks',
  samples: 'Agent examples',
}

// "lab-safety-document-intake" is "Safety checks · Document Assistant"; null for any other test set id.
export function builtInSetName(
  datasetId: string,
  templates?: Map<string, string>,
) {
  const [, set, template] =
    /^lab-(standard|safety|samples)-(.+)$/.exec(datasetId) ?? []
  if (!set) return null
  const label = templates?.get(template)
  const name =
    sampleName(template) ??
    (label
      ? agentDisplayName(label)
      : template.charAt(0).toUpperCase() + template.slice(1).replace(/-/g, ' '))
  return `${builtInSets[set]} · ${name}`
}

// A view copy of a report with setups named for people. Exports keep the recorded report for redaction and JSON.
export function withAgentNames(report: ExperimentReport): ExperimentReport {
  return {
    ...report,
    configs: report.configs.map((config) => ({
      ...config,
      label: agentDisplayName(config.label),
    })),
  }
}
