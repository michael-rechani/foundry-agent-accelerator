import { useEffect, useEffectEvent, useRef } from 'react'
import { claimWarmSlot, requestWarm, warmKey, warmTarget } from './session-warm'
import type { Agent, Config } from './workspace-config'

// Start times of the warm-ups this page started in the last 25 minutes. It is
// shared by every chat in the page, so switching agents cannot exceed the cap.
const warmStarts: number[] = []

// Starts the agent's Foundry session once per chat thread, as soon as the agent
// is on screen, so the first message does not wait for it. A chat is marked
// before the cap is checked, so a skipped warm-up is never retried.
export function useSessionWarm(
  config: Config | undefined,
  agent: Agent | undefined,
  thread: string | undefined,
  hasTurns: boolean,
  active: boolean,
) {
  const warmed = useRef(new Set<string>())
  const warm = useEffectEvent(() => {
    const target = warmTarget(config, agent, thread, hasTurns ? 1 : 0)
    if (!target) return
    const key = warmKey(target)
    if (warmed.current.has(key)) return
    warmed.current.add(key)
    if (!claimWarmSlot(warmStarts, Date.now())) return
    void requestWarm(target)
  })

  useEffect(() => {
    if (active) warm()
  }, [active, config?.session_warm, agent?.id, thread, hasTurns])
}
