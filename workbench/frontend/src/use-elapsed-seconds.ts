import { useEffect, useState } from 'react'

// Tracks whole elapsed seconds from a shared turn start timestamp so timing
// stays continuous across waiting -> streaming transitions without resetting.
export function useElapsedSeconds(startedAt: number | null) {
  const [fallbackStart] = useState(() => Date.now())
  const origin = startedAt ?? fallbackStart
  const [elapsed, setElapsed] = useState(() =>
    Math.max(0, Math.floor((Date.now() - origin) / 1000)),
  )

  useEffect(() => {
    const timer = window.setInterval(() => {
      const next = Math.max(0, Math.floor((Date.now() - origin) / 1000))
      setElapsed((prev) => (prev === next ? prev : next))
    }, 500)
    return () => window.clearInterval(timer)
  }, [origin])

  return elapsed
}
