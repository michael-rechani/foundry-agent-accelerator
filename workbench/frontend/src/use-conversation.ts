import { useEffect, useRef, useState } from 'react'
import { parseRoutingInfo, type RoutingStatus } from './auto-route'
import type { ImportedBlueprint } from './bundle-import'
import type { ChatFailure } from './chat-failure'
import type { Turn } from './conversation-types'
import type { DemoScenario } from './demo-scenarios'
import type { AttachedDocument } from './file-attachments'
import { readModelObservation } from './model-observation'
import { preloadMarkdown } from './markdown-loader'
import { loadRecordedAnswer } from './recorded-answer-client'
import {
  pause,
  recordedTurn,
  REVEAL_MS,
  type RecordedState,
} from './recorded-answer'
import { parseSources } from './sources'

export type SavedVersion = { id: string; _etag: string }

export type StreamingState = {
  text: string
  startedAt?: number
  status?: string
  tool?: string
  routing?: RoutingStatus
}

// Identifies one conversation so the server can reuse its warm agent session.
const newThread = () =>
  typeof crypto.randomUUID === 'function' ? crypto.randomUUID() : undefined

// The state of the chat on screen: which agent, the messages so far, the draft
// and whether it has been saved to shared history.
export function useConversation(defaultAgent: string | undefined) {
  const [selectedId, setSelected] = useState('')
  const selected = selectedId || defaultAgent || ''
  const [draft, setDraft] = useState('')
  // The text the app put in the message box, so a draft the user never touched
  // isn't counted as work they would lose.
  const [seed, setSeed] = useState('')
  const [turns, setTurns] = useState<Turn[]>([])
  const [pending, setPending] = useState('')
  const [streaming, setStreaming] = useState<StreamingState | null>(null)
  const [turnStartedAt, setTurnStartedAt] = useState<number | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<ChatFailure | null>(null)
  const [saved, setSaved] = useState<SavedVersion | null>(null)
  const [dirty, setDirty] = useState(false)
  const [activeDemo, setActiveDemo] = useState<DemoScenario | null>(null)
  const [importedBlueprint, setImportedBlueprint] =
    useState<ImportedBlueprint | null>(null)
  const [attachment, setAttachment] = useState<AttachedDocument | null>(null)
  const [thread, setThread] = useState(newThread)
  // The preview's recorded answer for the example on screen; never a live turn.
  const [recorded, setRecorded] = useState<RecordedState | null>(null)
  const recordedRun = useRef<AbortController | null>(null)
  useEffect(() => () => recordedRun.current?.abort(), [])

  function dropRecorded() {
    recordedRun.current?.abort()
    recordedRun.current = null
    setRecorded(null)
  }

  // Loads the recorded answer, then shows it after a short cosmetic pause. If
  // none is recorded the example looks exactly as it did before.
  async function showRecorded(templateId: string, question: string) {
    dropRecorded()
    const run = new AbortController()
    recordedRun.current = run
    const answer = await loadRecordedAnswer(templateId, run.signal)
    if (run.signal.aborted || !answer) return
    setRecorded({ status: 'loading' })
    // The formatter is fetched during the pause, so the answer opens fully
    // formed. A slow fetch never holds the answer back past the pause.
    await Promise.all([
      pause(REVEAL_MS, run.signal),
      Promise.race([preloadMarkdown(), pause(REVEAL_MS, run.signal)]),
    ])
    if (!run.signal.aborted)
      setRecorded({ status: 'ready', turn: recordedTurn(answer, question) })
  }

  function changeEmptyChatAgent(agentId: string) {
    if (turns.length || busy || pending || streaming || activeDemo || recorded)
      return false
    setSelected(agentId)
    setThread(newThread())
    setError(null)
    return true
  }

  function reset(agentId: string, initialDraft = '') {
    dropRecorded()
    setSelected(agentId)
    setThread(newThread())
    setTurns([])
    setDraft(initialDraft)
    setSeed(initialDraft)
    setPending('')
    setStreaming(null)
    setTurnStartedAt(null)
    setError(null)
    setSaved(null)
    setDirty(false)
    setActiveDemo(null)
    setImportedBlueprint(null)
    setAttachment(null)
  }

  function prefill(text: string) {
    pinSelection()
    setDraft(text)
    setSeed(text)
  }

  function pinSelection() {
    if (selected) setSelected(selected)
  }

  function restore(agentId: string, version: SavedVersion, stored: Turn[]) {
    dropRecorded()
    setSaved(version)
    setSelected(agentId)
    setThread(newThread())
    setTurns(
      stored.map((turn) => {
        const observed = readModelObservation(turn.result.model_observation)
        const routing = parseRoutingInfo(turn.result.routing)
        const sources = parseSources(turn.result.sources)
        return {
          ...turn,
          result: {
            ...turn.result,
            ...('model_observation' in turn.result
              ? { model_observation: observed.observation }
              : {}),
            ...(sources.length ? { sources } : { sources: undefined }),
            ...(routing ? { routing } : { routing: undefined }),
          },
          stored: true,
          modelObservationInvalid: observed.invalid || undefined,
        }
      }),
    )
    setDirty(false)
    setDraft('')
    setSeed('')
    setPending('')
    setStreaming(null)
    setTurnStartedAt(null)
    setError(null)
    setActiveDemo(null)
    setImportedBlueprint(null)
    setAttachment(null)
  }

  return {
    selected,
    pinSelection,
    draft,
    seed,
    turns,
    pending,
    streaming,
    turnStartedAt,
    busy,
    error,
    saved,
    dirty,
    activeDemo,
    importedBlueprint,
    attachment,
    thread,
    recorded,
    setDraft,
    setTurns,
    setPending,
    setStreaming,
    setTurnStartedAt,
    setBusy,
    setError,
    setSaved,
    setDirty,
    setActiveDemo,
    setImportedBlueprint,
    setAttachment,
    reset,
    changeEmptyChatAgent,
    prefill,
    restore,
    showRecorded,
  }
}

export type Conversation = ReturnType<typeof useConversation>
