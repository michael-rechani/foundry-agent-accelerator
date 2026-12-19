import { isAutoRouteId } from './auto-route.ts'
import type { Agent, Config } from './workspace-config'

type WarmTarget = { agentId: string; thread: string }

// The Lab keeps a hosted session for 25 minutes (DEFAULT_SESSION_REUSE_SECONDS
// in workbench/app.py), so more warm-ups than this in one window only create
// sessions nobody will use.
export const WARM_WINDOW_MS = 25 * 60 * 1000
export const MAX_WARMS_PER_WINDOW = 6

// Only hosted agents have a Foundry session worth starting early: the Lab's
// own agents, and Auto-route, which the Lab warms through its fallback agent.
// Prompt agents have no session, and previews, the designer and created agents
// call the model directly, so warming them would cost a real model call.
export function warmTarget(
  config: Config | undefined,
  agent: Agent | undefined,
  thread: string | undefined,
  turnCount: number,
): WarmTarget | undefined {
  if (!config?.session_warm || config.mode !== 'private') return undefined
  if (!agent || !thread || turnCount > 0) return undefined
  if (isAutoRouteId(agent.id)) {
    return config.auto_route?.enabled
      ? { agentId: agent.id, thread }
      : undefined
  }
  if (agent.agent_kind === 'prompt') return undefined
  if (!config.agents.some((item) => item.id === agent.id)) return undefined
  return { agentId: agent.id, thread }
}

export function warmKey(target: WarmTarget): string {
  return `${target.agentId}:${target.thread}`
}

// Caps how many warm-ups one browser starts per window, so opening new chats
// or switching agents over and over cannot pile up idle sessions. `starts`
// holds the start times of warm-ups still inside the window.
export function claimWarmSlot(
  starts: number[],
  now: number,
  max = MAX_WARMS_PER_WINDOW,
  windowMs = WARM_WINDOW_MS,
): boolean {
  while (starts.length > 0 && now - starts[0] >= windowMs) starts.shift()
  if (starts.length >= max) return false
  starts.push(now)
  return true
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
