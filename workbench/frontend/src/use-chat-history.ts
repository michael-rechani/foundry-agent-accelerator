import { useRef, useState } from 'react'
import {
  creationRequest,
  parseCreatedAgent,
  type CreatedAgentState,
} from './agent-creation-client'
import type { View } from './ChatSidebar'
import type { SavedChat } from './HistoryView'
import { isDesignerId } from './agent-designer'
import { useHistoryClient } from './history-client'
import type { Conversation } from './use-conversation'
import type { Agent, Config } from './workspace-config'

// Shared history: the list of saved chats, and saving, opening and deleting
// them. Each action keeps the local messages if it fails.
export function useChatHistory({
  config,
  conversation,
  chat,
  design,
  availableAgents,
  createdAgents,
  setView,
  setNotice,
}: {
  config: Config | null
  conversation: Conversation
  chat: Conversation
  design: Conversation
  availableAgents: Agent[]
  createdAgents: CreatedAgentState
  setView: (view: View) => void
  setNotice: (notice: string) => void
}) {
  const { selected, turns, busy, saved, setSaved, setDirty } = conversation
  const [historyBusy, setHistoryBusy] = useState(false)
  const [savedChats, setSavedChats] = useState<SavedChat[]>([])
  const [historyLoaded, setHistoryLoaded] = useState(false)
  const [cursor, setCursor] = useState<string | null>(null)
  const recentTried = useRef(false)
  const ownerScoped = config?.history_scope === 'owner'
  const historyRequest = useHistoryClient(
    config?.history_timeout_ms,
    ownerScoped,
  )

  // Fills the sidebar's recent chats without opening the history page. A
  // failure leaves the list as it was.
  async function loadRecent(force = false) {
    if (!force && (recentTried.current || historyLoaded)) return
    recentTried.current = true
    try {
      const data = await historyRequest('')
      setSavedChats(data.items)
      setCursor(data.cursor)
    } catch {
      // The history page reports problems when it is opened.
    }
  }

  async function listHistory(more = false) {
    if (historyBusy) return
    setView('history')
    setHistoryBusy(true)
    setNotice('')
    try {
      const data = await historyRequest(
        more && cursor ? `?cursor=${encodeURIComponent(cursor)}` : '',
      )
      setSavedChats((previous) =>
        more ? [...previous, ...data.items] : data.items,
      )
      setHistoryLoaded(true)
      setCursor(data.cursor)
    } catch (problem) {
      setNotice(
        problem instanceof Error ? problem.message : 'History unavailable.',
      )
    } finally {
      setHistoryBusy(false)
    }
  }

  async function saveChat() {
    if (!turns.length || busy || historyBusy) return
    setHistoryBusy(true)
    try {
      const data = await historyRequest(saved ? `/${saved.id}` : '', {
        method: saved ? 'PUT' : 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...(saved ? { 'If-Match': saved._etag } : {}),
        },
        body: JSON.stringify({
          agent_id: selected,
          turns: turns.map(({ question, result, rating }) => ({
            question,
            result,
            ...(rating ? { rating } : {}),
          })),
        }),
      })
      setSaved(data)
      setDirty(false)
      void loadRecent(true)
      setNotice(
        ownerScoped
          ? `Completed replies and your ratings saved to your history for ${config?.retention_days} days. Drafts are not saved.`
          : `Completed replies and your ratings saved to shared history for ${config?.retention_days} days. Drafts are not saved.`,
      )
    } catch (problem) {
      setNotice(problem instanceof Error ? problem.message : 'Save failed.')
    } finally {
      setHistoryBusy(false)
    }
  }

  async function openChat(item: SavedChat) {
    if (busy || historyBusy) return
    setHistoryBusy(true)
    try {
      const data = await historyRequest(`/${item.id}`)
      if (
        !availableAgents.some((entry) => entry.id === data.agent_id) &&
        data.agent_id.startsWith('created-')
      ) {
        const record = parseCreatedAgent(
          await creationRequest(`agents/${data.agent_id}`),
        )
        if (!record.agent)
          throw new Error(
            'The saved conversation uses an agent that is no longer ready.',
          )
        createdAgents.update(record)
      }
      if (data.agent_id !== item.agent_id)
        throw new Error(
          'This conversation changed. Refresh history and open it again.',
        )
      const target = isDesignerId(data.agent_id) ? design : chat
      target.restore(
        data.agent_id,
        { id: data.id, _etag: data._etag },
        data.turns,
      )
      setNotice('')
      setView(isDesignerId(data.agent_id) ? 'build' : 'chat')
    } catch (problem) {
      setNotice(problem instanceof Error ? problem.message : 'Open failed.')
    } finally {
      setHistoryBusy(false)
    }
  }

  async function deleteChat(item: SavedChat) {
    if (busy || historyBusy) return
    setHistoryBusy(true)
    try {
      const current = await historyRequest(`/${item.id}`)
      await historyRequest(`/${item.id}`, {
        method: 'DELETE',
        headers: { 'If-Match': current._etag },
      })
      setSavedChats((previous) =>
        previous.filter((chat) => chat.id !== item.id),
      )
      for (const target of [chat, design]) {
        if (target.saved?.id !== item.id) continue
        target.setSaved(null)
        target.setDirty(target.turns.length > 0)
      }
      setNotice(
        ownerScoped
          ? 'Deleted from your saved history.'
          : 'Deleted from shared history.',
      )
    } catch (problem) {
      setNotice(problem instanceof Error ? problem.message : 'Delete failed.')
    } finally {
      setHistoryBusy(false)
    }
  }

  return {
    historyBusy,
    savedChats,
    historyLoaded,
    cursor,
    listHistory,
    loadRecent,
    saveChat,
    openChat,
    deleteChat,
  }
}
