import { useEffect, useEffectEvent, useRef } from 'react'
import { requestWarm, warmKey, warmTarget } from './session-warm'
import type { Agent, Config } from './workspace-config'

// Starts the hosted agent's Foundry session once per chat thread, as soon as
// the agent is on screen, so the first message does not wait for it.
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
    void requestWarm(target)
  })

  useEffect(() => {
    if (active) warm()
  }, [active, config?.session_warm, agent?.id, thread, hasTurns])
}
