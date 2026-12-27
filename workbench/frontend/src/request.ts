import type { TourData } from './tour/recorded-api.ts'

declare const __LAB_TOUR__: boolean
declare const __LAB_TOUR_DATA__: TourData

function fetchResponse(url: string, options: RequestInit) {
  if (typeof __LAB_TOUR__ !== 'undefined' && __LAB_TOUR__)
    return import('./tour/recorded-api.ts').then(({ recordedResponse }) =>
      recordedResponse(__LAB_TOUR_DATA__, url, options),
    )
  return fetch(url, options)
}

// Proxies and gateways can return HTML or empty error bodies; callers then fall
// back to their generic messages instead of surfacing a JSON parse error.
export async function readJson(response: Response) {
  if (response.type === 'opaqueredirect') return {}
  const text = await response.text()
  try {
    return JSON.parse(text)
  } catch {
    if (response.ok)
      throw new Error('The server returned an unreadable response.')
    return {}
  }
}

export async function requestJson(
  url: string,
  options: RequestInit,
  signal: AbortSignal,
) {
  signal.throwIfAborted()
  let cancel = () => {}
  const cancelled = new Promise<never>((_resolve, reject) => {
    cancel = () => reject(new DOMException('Request cancelled', 'AbortError'))
    signal.addEventListener('abort', cancel, { once: true })
  })
  try {
    const result = await Promise.race([
      fetchResponse(url, { ...options, signal }).then(async (response) => ({
        response,
        data: await readJson(response),
      })),
      cancelled,
    ])
    signal.throwIfAborted()
    return result
  } finally {
    signal.removeEventListener('abort', cancel)
  }
}

export function errorBody(value: unknown): {
  error?: string
  request_id?: string
} {
  if (typeof value !== 'object' || value === null || Array.isArray(value))
    return {}
  return {
    error:
      'error' in value && typeof value.error === 'string'
        ? value.error
        : undefined,
    request_id:
      'request_id' in value && typeof value.request_id === 'string'
        ? value.request_id
        : undefined,
  }
}
