import { useEffect, useRef, type ReactNode } from 'react'
import { crumbs, type View } from './navigation'

export function AppShell({
  className,
  view,
  title,
  sidebar,
  children,
  overlays,
}: {
  className: string
  view: View
  title?: string
  sidebar: ReactNode
  children: ReactNode
  overlays: ReactNode
}) {
  const workspace = useRef<HTMLDivElement>(null)
  const previousView = useRef(view)

  useEffect(() => {
    const [section, page] = crumbs[view]
    document.title = `${page} · ${section} · ${title || 'Foundry Agent Lab'}`
  }, [view, title])

  useEffect(() => {
    if (previousView.current === view) return
    previousView.current = view
    const target =
      workspace.current?.querySelector<HTMLElement>('main h1') ??
      workspace.current?.querySelector<HTMLElement>('main')
    if (target) {
      target.tabIndex = -1
      target.focus({ preventScroll: true })
    }
  }, [view])

  return (
    <div className={className}>
      {sidebar}
      <div className="chat-workspace" ref={workspace}>
        {children}
      </div>
      {overlays}
    </div>
  )
}
