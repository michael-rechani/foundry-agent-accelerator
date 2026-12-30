import { useEffect, useState } from 'react'
import { deleteKeptText, readKeptText, type KeptText } from '../evaluate-client'

export type Kept =
  | { state: 'loading' }
  | { state: 'ready'; text: KeptText; removal?: 'pending' | 'failed' }
  | { state: 'gone' }
  | { state: 'deleted' }
  | { state: 'error' }

// The run owner's kept question and answer text. Nobody else gets it from the Lab, and it never enters the report.
// It leaves this page's memory at its expiry, like it does on the server.
const keptExpired = (text: KeptText) =>
  !(Date.parse(text.expiresAt) > Date.now())

export function useKeptText(runId: string) {
  const [kept, setKept] = useState<Kept>({ state: 'loading' })
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    if (!runId) return
    const abort = new AbortController()
    readKeptText(runId, abort.signal)
      .then((text) =>
        setKept(
          text && !keptExpired(text)
            ? { state: 'ready', text }
            : { state: 'gone' },
        ),
      )
      .catch(() => {
        if (!abort.signal.aborted) setKept({ state: 'error' })
      })
    return () => abort.abort()
  }, [runId, attempt])
  const expiresAt = kept.state === 'ready' ? kept.text.expiresAt : ''
  useEffect(() => {
    if (!expiresAt) return
    const timer = window.setTimeout(
      () => setKept({ state: 'gone' }),
      Math.max(0, Date.parse(expiresAt) - Date.now()),
    )
    return () => window.clearTimeout(timer)
  }, [expiresAt])
  const retry = () => {
    setKept({ state: 'loading' })
    setAttempt((value) => value + 1)
  }
  // Checked again on every render, so a reopened drawer never shows text past its expiry.
  const current: Kept =
    kept.state === 'ready' && keptExpired(kept.text) ? { state: 'gone' } : kept
  const remove = () => {
    if (kept.state !== 'ready' || kept.removal === 'pending') return
    setKept({ ...kept, removal: 'pending' })
    void deleteKeptText(runId)
      .then(() => setKept({ state: 'deleted' }))
      .catch(() =>
        // The text may have expired while the request was out.
        setKept((now) =>
          now.state === 'ready' ? { ...now, removal: 'failed' } : now,
        ),
      )
  }
  return { kept: current, remove, retry }
}
