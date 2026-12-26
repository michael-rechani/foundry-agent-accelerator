import { useEffect, useRef, type RefObject } from 'react'
import {
  parseRoutingInfo,
  parseRoutingStatus,
  type RoutingStatus,
} from './auto-route'
import type { Conversation } from './use-conversation'
import { preloadMarkdown } from './markdown-loader'
import {
  parseTurnTimings,
  reportedModelsFromObservation,
  toRawTurnTimings,
  type Measurement,
} from './performance-stats'
import {
  failureFromProblem,
  failureFromResponse,
  failureFromStreamError,
  makeFailure,
  type ChatFailure,
  type StreamErrorPayload,
} from './chat-failure'
import { chatLimits, requestPayload } from './chat-helpers'
import { composePromptWithAttachment } from './file-attachments'
import { errorBody, readJson } from './request'
import { readEventStream } from './sse'
import { readModelObservation } from './model-observation'
import { parseSources } from './sources'
import { parseUsage } from './token-usage'
import type { Agent, Config } from './workspace-config'

function parseJson(raw: string): Record<string, unknown> | null {
  try {
    const parsed: unknown = JSON.parse(raw)
    if (parsed && typeof parsed === 'object' && !Array.isArray(parsed))
      return parsed as Record<string, unknown>
  } catch {
    // Ignore malformed event payloads.
  }
  return null
}

async function fetchWithAbort(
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
    const response = await Promise.race([
      fetch(url, { ...options, signal }),
      cancelled,
    ])
    signal.throwIfAborted()
    return response
  } finally {
    signal.removeEventListener('abort', cancel)
  }
}

// Sends the draft to the agent, streaming live tokens when the server responds
// with SSE and falling back transparently to JSON responses.
export function useChatSubmit({
  config,
  agent,
  conversation,
  historyBusy,
  exceedsLimit,
  payload,
  model,
  editor,
  setNotice,
  onMeasure,
}: {
  config: Config | null
  agent: Agent | undefined
  conversation: Conversation
  historyBusy: boolean
  exceedsLimit: boolean
  payload: string
  model?: string
  editor: RefObject<HTMLTextAreaElement | null>
  setNotice: (notice: string) => void
  onMeasure: (measurement: Measurement) => void
}) {
  const {
    draft,
    attachment,
    busy,
    turns,
    selected,
    pinSelection,
    thread,
    importedBlueprint,
    setBusy,
    setError,
    setPending,
    setStreaming,
    setTurnStartedAt,
    setTurns,
    setDirty,
    setDraft,
    setAttachment,
  } = conversation
  const controller = useRef<AbortController | null>(null)

  useEffect(() => () => controller.current?.abort(), [])

  function submit() {
    if ((!draft.trim() && !attachment) || exceedsLimit) return
    const question = composePromptWithAttachment(draft, attachment)
    return send(question, payload, false, false, draft, attachment)
  }

  // Sends a suggested next step without touching what the person is typing.
  function ask(text: string) {
    const { exceedsLimit: over, payload: body } = chatLimits({
      config,
      turns,
      draft: text,
      selected,
      thread,
      model,
      importedBlueprint,
    })
    if (over) return
    return send(text, body, false, true)
  }

  // Asks the last question again without it or the answer in the history. The
  // new answer replaces the old one, which stays under it for comparison.
  function retry() {
    const last = turns[turns.length - 1]
    if (!last) return
    const { payload: body } = requestPayload({
      turns: turns.slice(0, -1),
      input: last.question,
      selected,
      thread,
      model,
      importedBlueprint,
    })
    return send(last.question, body, true)
  }

  async function send(
    question: string,
    body: string,
    retrying: boolean,
    keepDraft = false,
    restoreDraft = question,
    restoreAttachment: typeof attachment = null,
  ) {
    if (!config || config.mode === 'preview' || !agent || busy || historyBusy)
      return
    pinSelection()
    const abort = new AbortController()
    const started = performance.now()
    const startedAt = Date.now()
    const measurementId = crypto.randomUUID()
    controller.current = abort
    setTurnStartedAt(startedAt)
    setBusy(true)
    setStreaming(null)
    void preloadMarkdown()
    setError(null)
    setNotice('')
    if (!retrying) {
      setPending(question)
      // The message moves into the transcript while it is sent; a failure puts
      // it back in the box so it can be edited or retried.
      if (!keepDraft) {
        setDraft('')
        setAttachment(null)
      }
    }
    const timeout = window.setTimeout(
      () =>
        abort.abort(
          new DOMException('Review deadline exceeded', 'TimeoutError'),
        ),
      config.review_timeout_ms,
    )
    let serverTimedOut = false
    let reference: string | undefined
    let failure: ChatFailure | undefined
    let rafId: number | null = null
    const cancelFlush = () => {
      if (rafId !== null) {
        window.cancelAnimationFrame(rafId)
        rafId = null
      }
    }
    try {
      const response = await fetchWithAbort(
        '/api/reviews',
        {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            'X-Workbench-Request': '1',
            Accept: 'text/event-stream, application/json',
          },
          body,
        },
        abort.signal,
      )
      const contentType = (
        response.headers.get('content-type') || ''
      ).toLowerCase()
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      let data: any

      if (!response.ok) {
        const errorData = await readJson(response)
        reference = errorBody(errorData).request_id
        serverTimedOut = errorBody(errorData).error === 'timeout'
        failure = failureFromResponse(response, errorData)
        throw new Error(failure.message)
      }

      if (contentType.includes('text/event-stream') && response.body) {
        let accumulated = ''
        let pendingDelta = false
        let routingStatus: RoutingStatus | undefined
        let finalPayload: Record<string, unknown> | null = null
        let streamFailure: ChatFailure | undefined

        const flushDelta = () => {
          rafId = null
          if (!pendingDelta) return
          pendingDelta = false
          const snapshot = accumulated
          setStreaming({ text: snapshot, startedAt, routing: routingStatus })
        }

        const scheduleDelta = () => {
          pendingDelta = true
          if (rafId !== null) return
          if (typeof window.requestAnimationFrame === 'function') {
            rafId = window.requestAnimationFrame(flushDelta)
          } else {
            flushDelta()
          }
        }

        await readEventStream(
          response.body,
          ({ event, data: raw }) => {
            const parsed = parseJson(raw)
            if (!parsed) return
            if (event === 'start') {
              if (typeof parsed.request_id === 'string')
                reference = parsed.request_id
            } else if (event === 'delta') {
              if (typeof parsed.text === 'string' && parsed.text) {
                accumulated += parsed.text
                scheduleDelta()
              }
            } else if (event === 'status') {
              cancelFlush()
              pendingDelta = false
              const nextRouting = parseRoutingStatus(parsed)
              if (nextRouting) {
                routingStatus = nextRouting
                setStreaming({
                  text: accumulated,
                  startedAt,
                  routing: routingStatus,
                })
                return
              }
              const stage =
                typeof parsed.stage === 'string' ? parsed.stage : undefined
              const tool =
                typeof parsed.tool === 'string' ? parsed.tool : undefined
              setStreaming({
                text: accumulated,
                startedAt,
                status: stage,
                tool,
                routing: routingStatus,
              })
            } else if (event === 'reset') {
              cancelFlush()
              pendingDelta = false
              accumulated = ''
              setStreaming({ text: '', startedAt, routing: routingStatus })
            } else if (event === 'done') {
              cancelFlush()
              pendingDelta = false
              if (typeof parsed.request_id === 'string')
                reference = parsed.request_id
              finalPayload = parsed
            } else if (event === 'error') {
              cancelFlush()
              pendingDelta = false
              const err = parsed as StreamErrorPayload
              if (typeof err.request_id === 'string') reference = err.request_id
              serverTimedOut = err.error === 'timeout'
              streamFailure = failureFromStreamError(err, response)
            }
          },
          abort.signal,
        )
        cancelFlush()
        if (streamFailure) {
          failure = streamFailure
          throw new Error(streamFailure.message)
        }
        if (!finalPayload) {
          failure = makeFailure(
            'The stream ended before the reply completed.',
            { reference },
          )
          throw new Error(failure.message)
        }
        data = finalPayload
      } else {
        data = await readJson(response)
        reference = errorBody(data).request_id
      }

      const usage = parseUsage(data.usage)
      const observed = readModelObservation(data.model_observation)
      const routing = parseRoutingInfo(data.routing)
      const timings = parseTurnTimings(data.timings)
      const sources = parseSources(data.sources)
      const result = {
        ...data,
        ...('usage' in data ? { usage } : {}),
        ...('model_observation' in data
          ? { model_observation: observed.observation }
          : {}),
        ...(sources.length ? { sources } : { sources: undefined }),
        ...(routing ? { routing } : { routing: undefined }),
        ...(timings
          ? { timings: toRawTurnTimings(timings) }
          : { timings: undefined }),
      }
      setStreaming(null)
      setTurns((previous) => {
        if (!retrying)
          return [
            ...previous,
            {
              question,
              result,
              modelObservationInvalid: observed.invalid || undefined,
            },
          ]
        const last = previous[previous.length - 1]
        if (!last) return previous
        return [
          ...previous.slice(0, -1),
          {
            question,
            result,
            modelObservationInvalid: observed.invalid || undefined,
            earlier: [...(last.earlier ?? []), last.result],
          },
        ]
      })
      setDirty(true)
      setPending('')
      if (config?.mode === 'private') {
        const receipts = Array.isArray(result.receipts) ? result.receipts : []
        const failedTools = receipts
          .filter(
            (item: unknown): item is { verified: boolean; tool: string } =>
              !!item &&
              typeof item === 'object' &&
              (item as { verified?: unknown }).verified === false &&
              typeof (item as { tool?: unknown }).tool === 'string',
          )
          .map((item: { verified: boolean; tool: string }) => item.tool)
        onMeasure({
          id: measurementId,
          agent: agent.label,
          agentId: agent.id,
          outcome: 'completed',
          duration: performance.now() - started,
          at: Date.now(),
          reference,
          routedViaAuto: Boolean(routing),
          routedTarget: routing?.target_label,
          toolCount: receipts.length,
          ...(failedTools.length ? { failedTools } : {}),
          usage,
          ...(timings ? { timings } : {}),
          ...(observed.observation
            ? {
                deployment: observed.observation.deployment,
                reportedModels: reportedModelsFromObservation(
                  observed.observation,
                ),
                modelCalls: observed.observation.calls,
              }
            : {}),
        })
      }
    } catch (problem) {
      const timedOut =
        serverTimedOut || abort.signal.reason?.name === 'TimeoutError'
      const message = abort.signal.aborted
        ? timedOut
          ? 'Request timed out. Remote work may continue; no automatic retry was made.'
          : 'Stopped waiting. Remote work may continue; no automatic retry was made.'
        : undefined
      const shown =
        failure ??
        (message ? makeFailure(message) : failureFromProblem(problem))
      setError(shown)
      if (!retrying && !keepDraft) {
        setDraft((current) => current || restoreDraft)
        if (restoreAttachment) {
          setAttachment((current) => current ?? restoreAttachment)
        }
      }
      setPending('')
      if (config?.mode === 'private')
        onMeasure({
          id: measurementId,
          agent: agent.label,
          agentId: agent.id,
          outcome: timedOut
            ? 'timed-out'
            : abort.signal.aborted
              ? 'stopped'
              : 'failed',
          duration: performance.now() - started,
          at: Date.now(),
          reference: reference ?? failure?.reference,
          message: shown.message,
          httpStatus: shown.status,
          errorCode: timedOut ? 'timeout' : shown.code,
        })
    } finally {
      cancelFlush()
      window.clearTimeout(timeout)
      controller.current = null
      setStreaming(null)
      setTurnStartedAt(null)
      setBusy(false)
      editor.current?.focus()
    }
  }

  function stop() {
    controller.current?.abort()
  }

  return { submit, ask, retry, stop }
}
