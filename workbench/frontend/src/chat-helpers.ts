import { remixHistoryPrefix, type ImportedBlueprint } from './bundle-import.ts'
import type { Turn } from './conversation-types.ts'
import type { exportDemoChecks } from './demo-checks.ts'
import { saveFile } from './save-file.ts'
import type { Agent, Config } from './workspace-config.ts'

// Where this conversation stands against saved history, in a few words.
export function saveStateText({
  isPreview,
  saved,
  dirty,
  draft,
  ownerScoped = false,
}: {
  isPreview: boolean
  saved: boolean
  dirty: boolean
  draft: string
  ownerScoped?: boolean
}) {
  if (isPreview) return 'Preview · not saved'
  if (!saved) return 'Not saved'
  if (dirty) return 'Unsaved changes'
  return draft ? 'Draft not saved' : ownerScoped ? 'Saved' : 'Saved / shared'
}

// The request body for asking `input` after the given earlier turns.
export function requestPayload({
  turns,
  input,
  selected,
  thread,
  model,
  importedBlueprint,
}: {
  turns: Turn[]
  input: string
  selected: string
  thread: string | undefined
  model?: string
  importedBlueprint?: ImportedBlueprint | null
}) {
  const prefix = importedBlueprint ? remixHistoryPrefix(importedBlueprint) : []
  const history = [
    ...prefix,
    ...turns.flatMap((turn) => [
      { role: 'user', content: turn.question },
      { role: 'assistant', content: turn.result.text },
    ]),
  ]
  return {
    history,
    payload: JSON.stringify({
      agent_id: selected,
      input,
      history,
      thread,
      ...(model ? { model } : {}),
    }),
  }
}

// What a request would weigh, against the limits the Lab reports.
export function chatLimits({
  config,
  turns,
  draft,
  selected,
  thread,
  model,
  importedBlueprint,
}: {
  config: Config | null
  turns: Turn[]
  draft: string
  selected: string
  thread: string | undefined
  model?: string
  importedBlueprint?: ImportedBlueprint | null
}) {
  const { history, payload } = requestPayload({
    turns,
    input: draft,
    selected,
    thread,
    model,
    importedBlueprint,
  })
  const historyTurns = history.length / 2
  const characters =
    history.reduce((total, message) => total + [...message.content].length, 0) +
    [...draft].length
  const requestBytes = new TextEncoder().encode(payload).length
  const limitReasons = config
    ? [
        characters > config.max_characters ? 'Character limit exceeded.' : '',
        requestBytes > config.max_request_bytes
          ? 'Request byte limit exceeded.'
          : '',
        historyTurns > config.max_history_turns
          ? 'Conversation turn limit reached.'
          : '',
      ].filter(Boolean)
    : []
  const contextUsage = config
    ? Math.max(
        characters / config.max_characters,
        requestBytes / config.max_request_bytes,
        historyTurns / (config.max_history_turns + 1),
      )
    : 0
  return {
    payload,
    characters,
    requestBytes,
    limitReasons,
    exceedsLimit: limitReasons.length > 0,
    contextUsage,
  }
}

export function exportConversation(
  agent: Agent | undefined,
  turns: Turn[],
  draft: string,
  demo?: ReturnType<typeof exportDemoChecks>,
) {
  saveFile(
    'foundry-conversation.json',
    JSON.stringify({ agent: agent?.agent, turns, draft, demo }, null, 2),
    'application/json',
  )
}
