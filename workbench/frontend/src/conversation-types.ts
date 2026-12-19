import type { RoutingInfo } from './auto-route.ts'
import type { RawTurnTimings } from './performance-stats.ts'
import type { Source } from './sources.ts'
import type { Usage } from './token-usage'
import type { ModelObservation } from './model-observation'

export type Receipt = {
  tool: string
  call_id: string | null
  verified: boolean
  agent: string | null
  output: string | null
}

export type Result = {
  request_id: string
  agent: string
  text: string
  receipts: Receipt[]
  sources?: Source[]
  elapsed_ms: number
  // Absent on replies saved before token reporting; null when the service reported none.
  usage?: Usage | null
  // Only direct library previews report individual model calls.
  model_observation?: ModelObservation | null
  // Present when a turn was dispatched via Auto-route.
  routing?: RoutingInfo
  // Optional per-stage wall-clock timings reported on completed turns.
  timings?: RawTurnTimings
}

// A tester's verdict on one answer. It is saved to shared history with the
// conversation, and is included in the exported file.
export type Rating = { value: 'up' | 'down'; reason?: string }

export type Turn = {
  question: string
  result: Result
  stored?: boolean
  modelObservationInvalid?: boolean
  rating?: Rating
  // Earlier answers to this same question, oldest first, kept after "Try
  // again". Like a rating, they live only in this tab and the exported file.
  earlier?: Result[]
  // Set only on the answer the local preview shows from a past live run. It is
  // not a live reply, so it is never saved, rated or asked again.
  recorded?: { label: string; docsUrl: string }
}
