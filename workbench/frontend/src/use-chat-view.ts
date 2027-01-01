import { useCallback, useEffect, useState } from 'react'
import { canonicalHash, viewForHash, viewHashes, type View } from './navigation'
import type { Config } from './workspace-config'

const landing =
  import.meta.env.VITE_LAB_LANDING === 'benchmarks' ? 'benchmarks' : 'chat'

export function useChatView(config: Config | null) {
  const [selectedView, selectView] = useState<View>(() =>
    viewForHash(window.location.hash, landing),
  )
  useEffect(() => {
    const follow = () => {
      const current = window.location.hash
      const canonical = canonicalHash(current)
      if (canonical !== current)
        window.history.replaceState(window.history.state, '', canonical)
      selectView(viewForHash(canonical, landing))
    }
    follow()
    window.addEventListener('hashchange', follow)
    window.addEventListener('popstate', follow)
    return () => {
      window.removeEventListener('hashchange', follow)
      window.removeEventListener('popstate', follow)
    }
  }, [])
  const unavailable =
    (selectedView === 'create' || selectedView === 'created') &&
    config !== null &&
    !config.agent_creation
  const fallback: View =
    config?.library_preview?.enabled || config?.mode === 'preview'
      ? 'build'
      : 'chat'
  if (unavailable) selectView(fallback)
  useEffect(() => {
    const linked = viewForHash(window.location.hash, landing)
    if (
      config &&
      !config.agent_creation &&
      (linked === 'create' || linked === 'created')
    )
      window.history.replaceState(null, '', viewHashes[fallback])
  }, [config, selectedView, fallback])
  const setView = useCallback((next: View) => {
    const hash = viewHashes[next]
    if (window.location.hash !== hash) window.history.pushState(null, '', hash)
    selectView(next)
  }, [])
  const view: View = unavailable ? fallback : selectedView
  return { view, setView }
}
