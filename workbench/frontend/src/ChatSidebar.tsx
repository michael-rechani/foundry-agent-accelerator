import { useEffect, useRef } from 'react'
import {
  FlaskConical,
  Layers3,
  Library,
  MessageSquare,
  Network,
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

type Group = {
  id: string
  label?: string
  icon?: LucideIcon
  items: Item[]
  quiet?: boolean
}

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
          sidebar.querySelector<HTMLElement>('[aria-current="page"]')?.focus()
      }
    }
  }, [mobileOpen, onCloseMobile])

  const page = (target: View, extra?: Partial<Item>): Item => ({
    view: target,
    ...extra,
  })
  const groups: Group[] = [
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
      id: 'chat',
      label: 'Chat',
      icon: MessageSquare,
      items: [page('chat'), page('voice')],
    },
    {
      id: 'troubleshoot',
      label: 'Troubleshoot',
      icon: Stethoscope,
      items: [
        page('architecture', { alertCount: troubleshootAlertCount }),
        page('performance'),
      ],
    },
    {
      id: 'architecture',
      icon: Network,
      items: [page('infrastructure', { label: 'Architecture' })],
    },
    {
      id: 'developer',
      label: 'Developer tools',
      quiet: true,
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
  ]
  const wanted = activeNavItem(view, fromCompare)
  // A bookmarked agent page the sidebar leaves out highlights Browse agents.
  const listed = groups.some((group) =>
    group.items.some((item) => item.view === wanted),
  )
  const active = !listed && agentViews.includes(view) ? 'library' : wanted
  const holdsActive = (group: Group) =>
    group.items.some((item) => item.view === active)

  function choose(action: () => void) {
    action()
    onCloseMobile?.()
  }

  function renderItem(item: Item, Icon?: LucideIcon) {
    const label = item.label ?? crumbs[item.view][1]
    return (
      <button
        key={item.view}
        type="button"
        className={Icon ? 'nav-top' : undefined}
        disabled={item.enabled === false}
        aria-current={item.view === active ? 'page' : undefined}
        onClick={() => choose(item.onSelect ?? (() => onView(item.view)))}
        title={label}
      >
        {Icon && <Icon size={16} aria-hidden="true" />}
        <span>{label}</span>
        {item.alertCount ? (
          <span className="nav-alert-badge">
            <span aria-hidden="true">{item.alertCount}</span>
            <span className="visually-hidden">
              {`${item.alertCount} ${item.alertCount === 1 ? 'alert' : 'alerts'}`}
            </span>
          </span>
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
          aria-current={active === 'setup' ? 'page' : undefined}
          onClick={() => choose(() => onView('connect'))}
        >
          <Plus size={16} aria-hidden="true" />
          <span>New benchmark</span>
        </button>
        <nav aria-label="Workspace">
          {groups
            .filter((group) => !group.quiet || hood || holdsActive(group))
            .map((group) => {
              const Icon = group.icon
              return (
                <div
                  key={group.id}
                  className={
                    group.quiet ? 'nav-section nav-quiet' : 'nav-section'
                  }
                  role={group.label ? 'group' : undefined}
                  aria-labelledby={
                    group.label ? `nav-section-${group.id}` : undefined
                  }
                  data-active={holdsActive(group) ? 'true' : undefined}
                >
                  {group.label && (
                    <div
                      className="nav-section-label"
                      id={`nav-section-${group.id}`}
                    >
                      {Icon && <Icon size={16} aria-hidden="true" />}
                      {group.label}
                    </div>
                  )}
                  {group.items.map((item) =>
                    item.view === 'chat'
                      ? chatRow(item)
                      : renderItem(item, group.label ? undefined : Icon),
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
              <small>{hood ? 'Operations & logs' : 'Off'}</small>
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
