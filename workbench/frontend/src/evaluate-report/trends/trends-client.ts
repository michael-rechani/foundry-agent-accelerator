import { requestJson } from '../../request.ts'
import { FETCH_DAYS, parseTrends, type TrendsData } from './trends-model.ts'

export type TrendsResult =
  | { kind: 'ok'; data: TrendsData }
  // The endpoint does not exist yet, or could not be reached. The page shows a calm "not available yet" message.
  | { kind: 'unavailable' }

const TIMEOUT_MS = 30_000

export const trendsUrl = (days = FETCH_DAYS, agent?: string) =>
  `/api/evaluate/trends?${agent ? `agent=${encodeURIComponent(agent)}&` : ''}days=${days}&include_partial=true`

// Asks for the runs of the last FETCH_DAYS days, so the longest range and the period before it are both covered.
// A 404 or a network failure is "not available yet". Any other failure throws with a sentence the page can show.
export async function loadTrends(signal: AbortSignal): Promise<TrendsResult> {
  const controller = new AbortController()
  const forward = () => controller.abort()
  signal.addEventListener('abort', forward, { once: true })
  const timer = setTimeout(forward, TIMEOUT_MS)
  try {
    if (signal.aborted) forward()
    const headers = new Headers({ 'X-Workbench-Request': '1' })
    const { response, data } = await requestJson(
      trendsUrl(),
      { headers },
      controller.signal,
    )
    if (response.status === 404) return { kind: 'unavailable' }
    if (!response.ok)
      throw new Error('Trends could not be loaded. Try again in a moment.')
    return { kind: 'ok', data: parseTrends(data) }
  } catch (error) {
    if (signal.aborted) throw error
    // fetch rejects with a TypeError when the network fails.
    if (error instanceof TypeError) return { kind: 'unavailable' }
    if (error instanceof DOMException && error.name === 'AbortError')
      throw new Error('Trends took too long to load. Try again in a moment.')
    throw error
  } finally {
    clearTimeout(timer)
    signal.removeEventListener('abort', forward)
  }
}
