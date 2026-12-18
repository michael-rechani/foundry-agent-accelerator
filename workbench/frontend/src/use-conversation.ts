import { useState } from 'react'
import { parseRoutingInfo, type RoutingStatus } from './auto-route'
import type { ImportedBlueprint } from './bundle-import'
import type { ChatFailure } from './chat-failure'
import type { Turn } from './conversation-types'
import type { DemoScenario } from './demo-scenarios'
import type { AttachedDocument } from './file-attachments'
import { readModelObservation } from './model-observation'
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

  function reset(agentId: string, initialDraft = '') {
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
    setDraft(text)
    setSeed(text)
  }

  function restore(agentId: string, version: SavedVersion, stored: Turn[]) {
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
    prefill,
    restore,
  }
}

export type Conversation = ReturnType<typeof useConversation>
