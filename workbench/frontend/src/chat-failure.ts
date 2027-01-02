import { FIREWALL_BLOCKED_MESSAGE, errorBody } from './request.ts'

// What a failed send tells the visitor: a plain sentence about what happened
// and what to do, with the technical reference kept apart from the sentence.
export type ChatFailure = {
  message: string
  code?: string
  status?: number
  reference?: string
  // Seconds the server asked the visitor to wait before trying again.
  retryAfter?: number
  // Plain text for "Copy details", for sharing with an operator.
  details: string
}

export const failureMessages: Record<string, string> = {
  firewall_blocked: FIREWALL_BLOCKED_MESSAGE,
  preview_only:
    'Foundry isn’t connected in local preview, so no agent call was made.',
  busy: 'The Lab is handling a lot of requests right now. Wait a moment and try again.',
  timeout:
    'This reply timed out. The agent may still finish in the background — wait a moment before retrying.',
  backend_unavailable:
    'Could not reach Microsoft Foundry right now. Try again shortly, or check private connectivity and access.',
  incomplete_response:
    'The agent stopped before finishing its reply. Try sending your message again.',
  response_too_large:
    'The reply was too long to display here. Try asking for a shorter summary.',
  content_filtered:
    'Foundry’s content safety filter blocked this message. Rephrase it and try again.',
  request_too_large:
    'This conversation is too large to send. Shorten your message or start a new chat.',
  invalid_request:
    'The Lab couldn’t accept that message. Check its length and selected agent, then try again.',
  agent_disabled:
    'This agent is no longer enabled for Chat. Refresh or check Browse agents before sending again.',
  foundry_version_unavailable:
    'The Lab couldn’t verify the approved Foundry version. It did not switch versions. Try again or ask your Lab operator to check the link.',
  auto_route_unavailable:
    'Auto-Route needs at least two enabled agents that can answer directly. Refresh or check Browse agents.',
  availability_unavailable:
    'Chat availability could not be checked. Wait a moment or refresh Browse agents.',
  request_not_allowed: 'This browser origin isn’t allowed to call the Lab.',
  library_preview_disabled:
    'Library previews are turned off here. Pick a ready agent, or create your own copy from the Library.',
  daily_limit_caller:
    'You’ve used your turns for today. The count restarts at midnight UTC. If you need more today, ask the Lab owner.',
  daily_limit_lab:
    'The Lab has used all of its turns for today. The count restarts at midnight UTC. If you need more today, ask the Lab owner.',
  lab_paused:
    'The Lab is paused by its owner, so it isn’t answering new messages. Pages and saved chats still open. Ask the Lab owner when it will be back.',
}

const busyWithCountdown =
  'The Lab is busy right now. Retry unlocks as soon as the countdown finishes.'
const gatewayMessage =
  'The Lab service took too long to respond or is temporarily unavailable. Wait a moment and try again.'
const notReachedMessage =
  'Couldn’t reach the Lab. Check your connection and try again.'
const maxRetryAfterSeconds = 120

function fallbackMessageForStatus(status?: number): string {
  if (!status)
    return 'Something went wrong sending that message. Try again, or copy the technical details if it keeps happening.'
  if (status === 401)
    return 'Your sign-in session expired or is missing. Refresh the page to sign in again, then retry.'
  if (status === 403)
    return 'This request was blocked by the Lab security filter or your sign-in session. Try refreshing the page, or simplify special characters or code snippets and send again.'
  if (status === 404)
    return 'That agent or endpoint could not be found. Try choosing another agent or refreshing the page.'
  if (status === 413)
    return 'This conversation is too large to send. Shorten your message or start a new chat.'
  if (status === 429)
    return 'Too many requests right now. Wait a moment and try again.'
  if (status >= 502 && status <= 504) return gatewayMessage
  if (status >= 500)
    return 'Something went wrong on the Lab server. Wait a moment and try again.'
  return 'We couldn’t complete that request. Try again, or copy the technical details if it keeps happening.'
}

// Retry-After can also be a date; only the seconds form drives a countdown.
function parseRetryAfter(value: string | null) {
  if (!value || !/^\d+$/.test(value.trim())) return undefined
  const seconds = Number(value)
  return seconds > 0 ? Math.min(seconds, maxRetryAfterSeconds) : undefined
}

export function makeFailure(
  message: string,
  extra: {
    reference?: string
    status?: number
    code?: string
    retryAfter?: number
  } = {},
): ChatFailure {
  const lines = [message]
  if (extra.status) lines.push(`HTTP ${extra.status}`)
  if (extra.reference) lines.push(`Reference: ${extra.reference}`)
  lines.push(`Time: ${new Date().toISOString()}`)
  return {
    message,
    code: extra.code || undefined,
    status: extra.status,
    reference: extra.reference,
    retryAfter: extra.retryAfter,
    details: lines.join('\n'),
  }
}

// Turns an error response into a failure. The server's own request id wins over
// the Front Door reference, which is the only one when a request is blocked
// before it reaches the Lab.
export function failureFromResponse(
  response: Response,
  value: unknown,
): ChatFailure {
  const data = errorBody(value)
  const code = typeof data.error === 'string' ? data.error : ''
  const status = response.status
  const reference =
    (typeof data.request_id === 'string' && data.request_id) ||
    response.headers.get('x-correlation-id') ||
    response.headers.get('x-azure-ref') ||
    undefined
  const retryAfter =
    code === 'busy'
      ? parseRetryAfter(response.headers.get('Retry-After'))
      : undefined
  let message = failureMessages[code]
  if (!message) message = fallbackMessageForStatus(status)
  if (retryAfter) message = busyWithCountdown
  return makeFailure(message, {
    reference,
    status,
    code: code || undefined,
    retryAfter,
  })
}

export type StreamErrorPayload = {
  error?: unknown
  request_id?: unknown
  status?: unknown
  retry_after?: unknown
}

// Turns an SSE `event: error` payload into the same ChatFailure shape as a
// non-streaming HTTP error response.
export function failureFromStreamError(
  payload: StreamErrorPayload,
  response?: Response,
): ChatFailure {
  const code = typeof payload.error === 'string' ? payload.error : ''
  const status =
    typeof payload.status === 'number' && Number.isFinite(payload.status)
      ? payload.status
      : undefined
  const reference =
    (typeof payload.request_id === 'string' && payload.request_id) ||
    response?.headers.get('x-correlation-id') ||
    response?.headers.get('x-azure-ref') ||
    undefined
  const rawRetry =
    typeof payload.retry_after === 'number' &&
    Number.isFinite(payload.retry_after)
      ? Math.ceil(payload.retry_after)
      : undefined
  const retryAfter =
    code === 'busy' && rawRetry && rawRetry > 0
      ? Math.min(rawRetry, maxRetryAfterSeconds)
      : undefined
  let message = failureMessages[code]
  if (!message) message = fallbackMessageForStatus(status)
  if (retryAfter) message = busyWithCountdown
  return makeFailure(message, {
    reference,
    status,
    code: code || undefined,
    retryAfter,
  })
}

export function failureFromProblem(problem: unknown): ChatFailure {
  if (problem instanceof TypeError)
    return makeFailure(notReachedMessage, { code: 'network_unreachable' })
  return makeFailure(
    problem instanceof Error ? problem.message : 'Request failed.',
  )
}
