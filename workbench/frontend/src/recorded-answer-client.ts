import { creationRequest } from './agent-creation-client'
import { parseRecordedAnswer, type RecordedAnswer } from './recorded-answer'

// Asks the preview for this example's recorded answer. Any problem, including
// "none recorded", gives null and the example behaves as it did before.
export async function loadRecordedAnswer(
  templateId: string,
  signal: AbortSignal,
): Promise<RecordedAnswer | null> {
  try {
    const value = await creationRequest(
      `recorded-answers/${encodeURIComponent(templateId)}`,
      {},
      signal,
    )
    return parseRecordedAnswer(value, templateId)
  } catch {
    return null
  }
}
