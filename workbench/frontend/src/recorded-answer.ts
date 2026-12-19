// A real answer from a past live run, shown by the local preview (no Azure).
// Uses erasable TypeScript only so `node --test` can import it directly.
import type { Turn } from './conversation-types.ts'

export type RecordedAnswer = {
  templateId: string
  caseId: string
  recordedOn: string
  model: string
  text: string
  label: string
  docsUrl: string
}

export type RecordedState =
  { status: 'loading' } | { status: 'ready'; turn: Turn }

// A short pause before the answer appears. It is only for looks, so it stays
// well under the wait of a live answer.
export const REVEAL_MS = 1200

function text(value: unknown): string | null {
  return typeof value === 'string' && value.trim() ? value : null
}

// Returns null for anything that is not a complete recorded answer for this
// example, so the screen falls back to showing no answer rather than a wrong one.
export function parseRecordedAnswer(
  value: unknown,
  templateId: string,
): RecordedAnswer | null {
  if (typeof value !== 'object' || value === null) return null
  const item = value as Record<string, unknown>
  const caseId = text(item.case_id)
  const recordedOn = text(item.recorded_on)
  const model = text(item.model)
  const answer = text(item.text)
  const label = text(item.label)
  const docsUrl = text(item.docs_url)
  if (
    item.template_id !== templateId ||
    !caseId ||
    !recordedOn ||
    !model ||
    !answer ||
    !label ||
    !docsUrl
  )
    return null
  // The label is what keeps this from passing as a live answer.
  if (!label.includes('No model was called.')) return null
  try {
    if (new URL(docsUrl).protocol !== 'https:') return null
  } catch {
    return null
  }
  return { templateId, caseId, recordedOn, model, text: answer, label, docsUrl }
}

// The recorded answer as a chat turn, so it renders like any other answer.
export function recordedTurn(answer: RecordedAnswer, question: string): Turn {
  return {
    question,
    result: {
      request_id: `recorded-${answer.templateId}`,
      agent: '',
      text: answer.text,
      receipts: [],
      elapsed_ms: 0,
    },
    recorded: { label: answer.label, docsUrl: answer.docsUrl },
  }
}

// Resolves after the delay, or at once if the signal aborts.
export function pause(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    if (signal.aborted) return resolve()
    const finish = () => {
      clearTimeout(timer)
      signal.removeEventListener('abort', finish)
      resolve()
    }
    const timer = setTimeout(finish, ms)
    signal.addEventListener('abort', finish, { once: true })
  })
}
