import type { Agent } from './workspace-config'

export const VOICE_TEMPLATE_IDS = new Set([
  'customer-support-escalation',
  'purchasing-order-assistant',
])

type ShowcaseRuntimeMeta = {
  kind: 'hosted' | 'prompt'
  label: string
}

export function describeShowcaseRuntime(
  agent: Agent,
): ShowcaseRuntimeMeta | null {
  const toolCount = Object.keys(agent.tools).length
  if (agent.agent_kind === 'prompt') {
    return {
      kind: 'prompt',
      label:
        toolCount > 0
          ? `Prompt \u00b7 ${toolCount} ${toolCount === 1 ? 'tool' : 'tools'}`
          : 'Prompt \u00b7 Zero container',
    }
  }
  if (toolCount > 0) {
    return {
      kind: 'hosted',
      label: `Hosted \u00b7 ${toolCount} ${toolCount === 1 ? 'tool' : 'tools'}`,
    }
  }
  if (agent.agent_kind === 'hosted') {
    return {
      kind: 'hosted',
      label: 'Hosted \u00b7 Container runtime',
    }
  }
  return null
}
