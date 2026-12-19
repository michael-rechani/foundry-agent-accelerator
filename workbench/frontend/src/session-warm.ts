import type { Agent, Config } from './workspace-config'

type WarmTarget = { agentId: string; thread: string }

// Only the Lab's own hosted agents have a Foundry session worth starting early.
// Prompt agents, previews, the designer, auto-route and created agents do not.
export function warmTarget(
  config: Config | undefined,
  agent: Agent | undefined,
  thread: string | undefined,
  turnCount: number,
): WarmTarget | undefined {
  if (!config?.session_warm || config.mode !== 'private') return undefined
  if (!agent || !thread || turnCount > 0) return undefined
  if (agent.agent_kind === 'prompt') return undefined
  if (!config.agents.some((item) => item.id === agent.id)) return undefined
  return { agentId: agent.id, thread }
}

export function warmKey(target: WarmTarget): string {
  return `${target.agentId}:${target.thread}`
}

// Fire and forget. A failed warm-up only means the first message starts the
// session itself, as it did before.
export async function requestWarm(target: WarmTarget): Promise<void> {
  try {
    await fetch('/api/warm', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-Workbench-Request': '1',
      },
      body: JSON.stringify({ agent_id: target.agentId, thread: target.thread }),
      keepalive: true,
    })
  } catch {
    // Ignored on purpose.
  }
}
