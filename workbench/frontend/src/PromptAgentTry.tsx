import { useEffect, useRef, useState } from 'react'
import { MessageSquare } from 'lucide-react'
import { asFailure, designRequest } from './design-loop-client'

export function PromptAgentTry({
  instructions,
  timeoutMs,
  disabled: blocked,
  active,
  onRunning,
  onTested,
}: {
  instructions: string
  timeoutMs: number
  disabled: boolean
  active?: boolean
  onRunning?: (running: boolean) => void
  onTested?: (instructions: string) => void
}) {
  const [open, setOpen] = useState(false)
  const disabled =
    blocked || active === false || [...instructions.trim()].length < 10
  const [sample, setSample] = useState('')
  const [consent, setConsent] = useState(false)
  const [answer, setAnswer] = useState('')
  const [error, setError] = useState('')
  const [running, setRunning] = useState(false)
  const request = useRef<AbortController | null>(null)

  useEffect(() => () => request.current?.abort(), [])
  useEffect(() => {
    if (active === false) request.current?.abort()
  }, [active])

  async function tryPrompt() {
    if (request.current || disabled || !sample.trim() || !consent) return
    const attempt = new AbortController()
    request.current = attempt
    onRunning?.(true)
    setRunning(true)
    setConsent(false)
    setAnswer('')
    setError('')
    try {
      const result = await designRequest(
        'prompt-agent-tries',
        { instructions, prompt: sample, confirm_cost: true },
        timeoutMs,
        attempt.signal,
      )
      if (
        !result ||
        typeof result !== 'object' ||
        !('text' in result) ||
        typeof result.text !== 'string' ||
        !result.text.trim()
      )
        throw new Error('The model did not return a usable response.')
      if (!attempt.signal.aborted) {
        setAnswer(result.text)
        onTested?.(instructions)
      }
    } catch (problem) {
      setError(
        attempt.signal.aborted
          ? 'Stopped waiting. A model call already sent may still incur charges.'
          : asFailure(problem).message,
      )
    } finally {
      request.current = null
      setRunning(false)
      onRunning?.(false)
    }
  }

  if (!open)
    return (
      <button
        type="button"
        className="library-primary"
        disabled={disabled}
        onClick={() => setOpen(true)}
      >
        <MessageSquare size={16} aria-hidden="true" /> Try a message
      </button>
    )

  return (
    <div
      className="spec-build spec-prompt-try"
      role="group"
      aria-label="Try a message"
    >
      <h5>Try a message</h5>
      <p>
        Send one message with the current instructions. This uses one model call
        without publishing an agent.
      </p>
      <label className="spec-prompt-field">
        Test message
        <textarea
          rows={3}
          maxLength={2000}
          value={sample}
          disabled={running}
          onChange={(event) => {
            setSample(event.target.value)
            setConsent(false)
            setAnswer('')
            setError('')
          }}
        />
      </label>
      <label className="creation-consent">
        <input
          type="checkbox"
          checked={consent}
          disabled={running}
          onChange={(event) => setConsent(event.target.checked)}
        />
        <span>I confirm this try can incur model charges.</span>
      </label>
      <div className="agent-spec-actions">
        <button
          type="button"
          className="library-primary"
          disabled={disabled || running || !sample.trim() || !consent}
          onClick={() => void tryPrompt()}
        >
          {running ? 'Waiting for the model…' : 'Run one try'}
        </button>
        <button
          type="button"
          className="inline-link"
          disabled={running}
          onClick={() => {
            setOpen(false)
            setConsent(false)
          }}
        >
          Close
        </button>
      </div>
      {error && (
        <p role="alert" className="spec-build-error">
          {error}
        </p>
      )}
      {answer && (
        <div role="status" className="spec-prompt-answer">
          <strong>Draft response</strong>
          <p>{answer}</p>
        </div>
      )}
    </div>
  )
}
