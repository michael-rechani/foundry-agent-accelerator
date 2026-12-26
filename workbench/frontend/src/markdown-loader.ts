import { useSyncExternalStore, type ComponentType } from 'react'

export type MarkdownRenderer = ComponentType<{ text: string }>

let renderer: MarkdownRenderer | undefined
let loading: Promise<MarkdownRenderer | undefined> | undefined
let failed = false
const listeners = new Set<() => void>()

export const loadedMarkdown = () => renderer

function subscribe(listener: () => void) {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

export function useMarkdownLoadFailed() {
  return useSyncExternalStore(subscribe, () => failed)
}

// The formatter is a separate script. Chat starts fetching it on the first
// Send, so it is usually ready by the time the answer arrives.
export function preloadMarkdown() {
  loading ??= import('./MarkdownText').then(
    (module) => (renderer = module.default),
    (error: unknown) => {
      // A failed module URL cannot reliably be retried within this page.
      console.warn('Could not load the chat Markdown renderer.', error)
      failed = true
      listeners.forEach((listener) => listener())
      return undefined
    },
  )
  return loading
}
