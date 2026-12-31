import { useEffect, useRef, useState } from 'react'
import {
  ChevronDown,
  ChevronRight,
  FlaskConical,
  Layers3,
  Library,
  MessageSquare,
  Plus,
  Stethoscope,
  X,
  type LucideIcon,
} from 'lucide-react'
import { FoundryLink } from './FoundryLink'
import type { SavedChat } from './HistoryView'
import { activeNavItem, agentViews, crumbs, type View } from './navigation'

const recentChatLimit = 3

export type { View } from './navigation'

type Item = {
  view: View
  label?: string
  enabled?: boolean
  count?: number
  alertCount?: number
  onSelect?: () => void
}

type Section = { id: string; label: string; items: Item[] }

type Group = Section & { icon: LucideIcon; sub?: Section }

export function ChatSidebar({
  title,
  view,
  fromCompare,
  agentPages,
  historyEnabled,
  ownerScoped = false,
  busy,
  historyBusy,
  historyCount,
  requestCount,
  troubleshootAlertCount = 0,
  hood,
  foundryPortal,
  mobileOpen = false,
  recentChats = [],
  activeChatId,
  onCloseMobile,
  onNewChat,
  onOpenRecent,
  onView,
  onHistory,
  onHood,
}: {
  title?: string
  view: View
  // Improve opened from a comparison highlights Compare.
  fromCompare?: boolean
  // Which Agents pages this Lab offers; published is their count.
  agentPages: { design: boolean; template: boolean; published?: number }
  historyEnabled: boolean
  ownerScoped?: boolean
  busy: boolean
  historyBusy: boolean
  historyCount?: number
  requestCount: number
  troubleshootAlertCount?: number
  hood: boolean
  foundryPortal?: string | null
  mobileOpen?: boolean
  // Saved chats, newest first. Only shown when the Lab already keeps history.
  recentChats?: SavedChat[]
  activeChatId?: string
  onCloseMobile?: () => void
  onNewChat: () => void
  onOpenRecent: (chat: SavedChat) => void
  onView: (view: View) => void
  onHistory: () => void
  onHood: (on: boolean) => void
}) {
  const sidebarRef = useRef<HTMLElement>(null)
  const closeRef = useRef<HTMLButtonElement>(null)
  const backdropRef = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    if (!mobileOpen || !onCloseMobile) return
    const sidebar = sidebarRef.current
    const close = closeRef.current
    if (!sidebar || !close) return
    const opener = document.activeElement
    const backdrop = backdropRef.current
    const drawerVisible = () => close.getClientRects().length > 0
    if (!drawerVisible()) {
      onCloseMobile()
      return
    }
    close.focus()
    const onResize = () => {
      if (!drawerVisible()) onCloseMobile()
    }
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault()
        onCloseMobile()
      } else if (event.key === 'Tab') {
        const controls = Array.from(
          sidebar.querySelectorAll<HTMLElement>(
            'button:not(:disabled), a[href], input:not(:disabled), summary, [tabindex="0"]',
          ),
        ).filter(
          (node) =>
            node.getClientRects().length > 0 &&
            getComputedStyle(node).visibility !== 'hidden',
        )
        const first = controls[0]
        const last = controls.at(-1)
        if (event.shiftKey && document.activeElement === first) {
          event.preventDefault()
          last?.focus()
        } else if (!event.shiftKey && document.activeElement === last) {
          event.preventDefault()
          first?.focus()
        }
      }
    }
    window.addEventListener('keydown', onKeyDown)
    window.addEventListener('resize', onResize)
    return () => {
      window.removeEventListener('keydown', onKeyDown)
      window.removeEventListener('resize', onResize)
      const active = document.activeElement
      if (
        active === document.body ||
        active === backdrop ||
        (active && sidebar.contains(active))
      ) {
        if (opener instanceof HTMLElement && opener.getClientRects().length)
          opener.focus()
        else
          // The current page's section may be folded; its header stands in.
          (
            sidebar.querySelector<HTMLElement>('[aria-current="page"]') ??
            sidebar.querySelector<HTMLElement>('[data-active] > button')
          )?.focus()
      }
    }
  }, [mobileOpen, onCloseMobile])

  const page = (target: View, extra?: Partial<Item>): Item => ({
    view: target,
    ...extra,
  })
  const groups: Group[] = [
    {
      id: 'chat',
      label: 'Chat',
      icon: MessageSquare,
      items: [page('chat'), page('voice')],
    },
    {
      id: 'benchmarks',
      label: 'Benchmarks',
      icon: FlaskConical,
      items: [
        page('benchmarks'),
        page('experiments'),
        page('compare'),
        page('trends'),
      ],
    },
    {
      id: 'agents',
      label: 'Agents',
      icon: Library,
      items: [
        page('library'),
        ...(agentPages.design ? [page('build')] : []),
        ...(agentPages.template ? [page('create')] : []),
        ...(agentPages.published === undefined
          ? []
          : [page('created', { count: agentPages.published })]),
      ],
    },
    {
      id: 'troubleshoot',
      label: 'Troubleshoot',
      icon: Stethoscope,
      items: [
        page('architecture', { alertCount: troubleshootAlertCount }),
        page('performance'),
        page('infrastructure'),
      ],
      sub: {
        id: 'developer',
        label: 'Developer tools',
        items: [
          page('operations'),
          page('log', { count: requestCount }),
          ...(historyEnabled
            ? [
                page('history', {
                  label: ownerScoped ? 'Recent chats' : 'Shared history',
                  count: historyCount,
                  enabled: !historyBusy,
                  onSelect: onHistory,
                }),
              ]
            : []),
        ],
      },
    },
  ]
  const pages = (group: Group) => [...group.items, ...(group.sub?.items ?? [])]
  const wanted = activeNavItem(view, fromCompare)
  // A bookmarked agent page the sidebar leaves out highlights Browse agents.
  const listed = groups.some((group) =>
    pages(group).some((item) => item.view === wanted),
  )
  const active = !listed && agentViews.includes(view) ? 'library' : wanted
  const holdsActive = (items: Item[]) =>
    items.some((item) => item.view === active)

  function choose(action: () => void) {
    action()
    onCloseMobile?.()
  }

  const alertBadge = (count: number) => (
    <span className="nav-alert-badge">
      <span aria-hidden="true">{count}</span>
      <span className="visually-hidden">
        {`${count} ${count === 1 ? 'alert' : 'alerts'}`}
      </span>
    </span>
  )

  // Where the current page lives. A new benchmark's steps belong to Benchmarks
  // without being listed there.
  const current = {
    section:
      groups.find((group) => holdsActive(pages(group)))?.id ??
      (active === 'setup' ? 'benchmarks' : undefined),
    sub: groups.find((group) => group.sub && holdsActive(group.sub.items))?.sub
      ?.id,
  }
  // Sections open on the current page until a header is clicked.
  const [browsed, setBrowsed] = useState<{
    view: View
    section?: string
    sub?: string
  }>()
  if (browsed && browsed.view !== view) setBrowsed(undefined)
  // A link to other content on the same page reopens the current section too.
  useEffect(() => {
    const reset = () => setBrowsed(undefined)
    window.addEventListener('hashchange', reset)
    return () => window.removeEventListener('hashchange', reset)
  }, [])
  const shown = browsed ?? { view, ...current }

  function renderHeader(
    section: Section,
    level: 'section' | 'sub',
    Icon?: LucideIcon,
  ) {
    const open = shown[level] === section.id
    const Chevron = open ? ChevronDown : ChevronRight
    const alerts = section.items.reduce(
      (total, item) => total + (item.alertCount ?? 0),
      0,
    )
    return (
      <button
        type="button"
        className="nav-section-label"
        aria-expanded={open}
        onClick={() =>
          setBrowsed({ ...shown, [level]: open ? undefined : section.id })
        }
      >
        {Icon && <Icon size={16} aria-hidden="true" />}
        <span id={`nav-section-${section.id}`}>{section.label}</span>
        {!open && current[level] === section.id && (
          <span className="visually-hidden">current section</span>
        )}
        {!open && alerts > 0 && alertBadge(alerts)}
        <Chevron className="nav-chevron" size={14} aria-hidden="true" />
      </button>
    )
  }

  function renderItem(item: Item) {
    const label = item.label ?? crumbs[item.view][1]
    return (
      <button
        key={item.view}
        type="button"
        disabled={item.enabled === false}
        aria-current={item.view === active ? 'page' : undefined}
        onClick={() => choose(item.onSelect ?? (() => onView(item.view)))}
        title={label}
      >
        <span>{label}</span>
        {item.alertCount ? (
          alertBadge(item.alertCount)
        ) : item.count !== undefined ? (
          <small>{item.count}</small>
        ) : null}
      </button>
    )
  }

  const recents = recentChats.slice(0, recentChatLimit)
  const chatRow = (item: Item) => (
    <div key={item.view} className="nav-chat-group">
      <div className="nav-chat-row">
        {renderItem(item)}
        <button
          type="button"
          className="nav-new-chat"
          disabled={busy || historyBusy}
          onClick={() => choose(onNewChat)}
          title="Start a new chat"
          aria-label="New chat"
        >
          <Plus size={16} aria-hidden="true" />
        </button>
      </div>
      {recents.length > 0 && (
        <ul className="nav-recents" aria-label="Recent chats">
          {recents.map((chat) => (
            <li key={chat.id}>
              <button
                type="button"
                className="nav-recent"
                disabled={busy || historyBusy}
                aria-current={chat.id === activeChatId ? 'true' : undefined}
                title={chat.title}
                onClick={() => choose(() => onOpenRecent(chat))}
              >
                <span>{chat.title}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )

  return (
    <>
      {mobileOpen && (
        <button
          ref={backdropRef}
          type="button"
          className="sidebar-backdrop"
          aria-label="Close navigation"
          onClick={onCloseMobile}
        />
      )}
      <aside
        ref={sidebarRef}
        id="workspace-sidebar"
        className={`chat-sidebar${mobileOpen ? ' open' : ''}`}
        role={mobileOpen ? 'dialog' : undefined}
        aria-modal={mobileOpen ? true : undefined}
        aria-label={mobileOpen ? 'Workspace navigation' : undefined}
      >
        <div className="chat-brand-row">
          <div className="chat-brand">
            <span className="brand-mark" aria-hidden="true">
              <Layers3 size={21} />
            </span>
            <span>{title || 'Foundry Agent Lab'}</span>
          </div>
          {onCloseMobile && (
            <button
              ref={closeRef}
              type="button"
              className="chat-icon sidebar-close"
              aria-label="Close navigation"
              onClick={onCloseMobile}
            >
              <X size={18} aria-hidden="true" />
            </button>
          )}
        </div>
        <button
          type="button"
          className="nav-new-benchmark"
          data-secondary={
            current.section === 'chat' || view === 'benchmarks' || undefined
          }
          aria-current={active === 'setup' ? 'page' : undefined}
          onClick={() => {
            setBrowsed(undefined)
            choose(() => onView('connect'))
          }}
        >
          <Plus size={16} aria-hidden="true" />
          <span>New benchmark</span>
        </button>
        <nav aria-label="Workspace">
          {groups.map((group) => {
            const { sub } = group
            return (
              <div
                key={group.id}
                className="nav-section"
                role="group"
                aria-labelledby={`nav-section-${group.id}`}
                data-active={current.section === group.id ? 'true' : undefined}
              >
                {renderHeader(group, 'section', group.icon)}
                {shown.section === group.id && (
                  <>
                    {group.items.map((item) =>
                      item.view === 'chat' ? chatRow(item) : renderItem(item),
                    )}
                    {sub && (hood || holdsActive(sub.items)) && (
                      <div
                        className="nav-section nav-sub"
                        role="group"
                        aria-labelledby={`nav-section-${sub.id}`}
                        data-active={
                          current.sub === sub.id ? 'true' : undefined
                        }
                      >
                        {renderHeader(sub, 'sub')}
                        {shown.sub === sub.id && sub.items.map(renderItem)}
                      </div>
                    )}
                  </>
                )}
              </div>
            )
          })}
        </nav>
        <div className="sidebar-footer">
          {hood && foundryPortal && (
            <FoundryLink href={foundryPortal}>
              Open project in Foundry
            </FoundryLink>
          )}
          <label className="hood-switch">
            <span>
              Developer tools
              <small>{hood ? 'Under Troubleshoot' : 'Off'}</small>
            </span>
            <input
              type="checkbox"
              // oxlint-disable-next-line jsx-a11y/role-has-required-aria-props -- A native checkbox already exposes its checked state to the switch role.
              role="switch"
              checked={hood}
              onChange={(event) => onHood(event.currentTarget.checked)}
            />
          </label>
        </div>
      </aside>
    </>
  )
}
