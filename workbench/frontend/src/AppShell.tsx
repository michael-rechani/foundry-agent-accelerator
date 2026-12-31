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
    const [section, page, subsection] = crumbs[view]
    document.title = [page, subsection, section, title || 'Foundry Agent Lab']
      .filter(Boolean)
      .join(' · ')
  }, [view, title])

  useEffect(() => {
    if (previousView.current === view) return
    previousView.current = view
    // Some pages keep a hidden heading mounted, so pick the one on screen.
    const shown = (selector: string) =>
      Array.from(
        workspace.current?.querySelectorAll<HTMLElement>(selector) ?? [],
      ).find((element) => element.getClientRects().length > 0)
    const target = shown('main h1') ?? shown('main')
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
