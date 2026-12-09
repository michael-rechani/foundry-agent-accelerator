import { useEffect, useLayoutEffect, useRef } from 'react'
import type { View } from './ChatSidebar'
import type { Turn } from './conversation-types'
import type { DemoScenario } from './demo-scenarios'

// Warns before the tab closes while there is something that would be lost.
export function useUnsavedWarning(unsaved: boolean) {
  useEffect(() => {
    if (!unsaved) return
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault()
      event.returnValue = ''
    }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [unsaved])
}

// Keeps the newest message in view. During live streaming, only follows the
// bottom when the visitor is already near it so reading upward is never yanked.
export function useConversationScroll(
  view: View,
  busy: boolean,
  turns: Turn[],
  activeDemo: DemoScenario | null,
  streamingText = '',
) {
  const bottom = useRef<HTMLDivElement>(null)
  const latestAnswer = useRef<HTMLElement>(null)
  const lastScroll = useRef({ busy: false, turns: 0, streamed: false })

  useEffect(() => {
    if (view !== 'chat' && view !== 'build') return
    const before = lastScroll.current
    const streamedNow = busy && streamingText.length > 0
    const hadStreamed = before.streamed || streamedNow
    lastScroll.current = {
      busy,
      turns: turns.length,
      streamed: busy ? hadStreamed : false,
    }
    const answered = before.busy && !busy && turns.length > before.turns
    const container = bottom.current?.parentElement
    if (activeDemo && !turns.length && !busy) {
      container?.scrollTo({ top: 0 })
    } else if (answered && latestAnswer.current) {
      if (before.streamed && container) {
        const distance =
          container.scrollHeight - container.scrollTop - container.clientHeight
        if (distance <= 160) bottom.current?.scrollIntoView({ block: 'end' })
        return
      }
      // Start at the question, collapsed to a few lines, so the answer opens
      // with what it answers in view.
      const question = latestAnswer.current.previousElementSibling
      ;(question ?? latestAnswer.current).scrollIntoView({ block: 'start' })
    } else if (streamedNow && container) {
      const distance =
        container.scrollHeight - container.scrollTop - container.clientHeight
      if (distance <= 160) bottom.current?.scrollIntoView({ block: 'end' })
    } else {
      bottom.current?.scrollIntoView({ block: 'end' })
    }
  }, [turns, busy, view, activeDemo, streamingText])

  return { bottom, latestAnswer }
}

// The message box grows with what is typed.
export function useAutoGrowEditor(draft: string, view: View) {
  const editor = useRef<HTMLTextAreaElement>(null)

  useLayoutEffect(() => {
    const resize = () => {
      if (!editor.current) return
      editor.current.style.height = 'auto'
      editor.current.style.height = `${editor.current.scrollHeight}px`
    }
    resize()
    window.addEventListener('resize', resize)
    return () => window.removeEventListener('resize', resize)
  }, [draft, view])

  return editor
}
