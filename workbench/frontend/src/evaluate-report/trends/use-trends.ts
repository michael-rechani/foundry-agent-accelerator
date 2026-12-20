import { useCallback, useEffect, useState } from 'react'
import { loadTrends, type TrendsResult } from './trends-client'

export type TrendsState =
  | { status: 'loading' }
  | { status: 'error'; message: string }
  | { status: 'ready'; result: TrendsResult }

// Loads the trends once when the page opens, and again when `retry` is called.
export function useTrends(): TrendsState & { retry: () => void } {
  const [attempt, setAttempt] = useState(0)
  const [state, setState] = useState<TrendsState>({ status: 'loading' })

  useEffect(() => {
    const controller = new AbortController()
    loadTrends(controller.signal).then(
      (result) => {
        if (!controller.signal.aborted) setState({ status: 'ready', result })
      },
      (error: unknown) => {
        if (controller.signal.aborted) return
        setState({
          status: 'error',
          message:
            error instanceof Error && error.message
              ? error.message
              : 'Trends could not be loaded. Try again in a moment.',
        })
      },
    )
    return () => controller.abort()
  }, [attempt])

  const retry = useCallback(() => {
    setState({ status: 'loading' })
    setAttempt((value) => value + 1)
  }, [])
  return { ...state, retry }
}
