import { useEffect, useRef } from 'react'
import {
  Activity,
  FlaskConical,
  History,
  Layers3,
  Library,
  MessageSquare,
  Network,
  Plus,
  ScrollText,
  X,
  type LucideIcon,
} from 'lucide-react'
import { FoundryLink } from './FoundryLink'
import type { SavedChat } from './HistoryView'
import { activeNavItem } from './navigation'

// How many saved chats show under Chat.
const recentChatLimit = 3

export type View =
  | 'library'
  | 'chat'
  | 'voice'
  | 'build'
  | 'create'
  | 'created'
  | 'operations'
  | 'architecture'
  | 'performance'
  | 'experiments'
  | 'trends'
  | 'evaluate'
  | 'log'
  | 'history'

export type Section = 'primary' | 'diagnostics'

type Item = {
  view: View
  label: string
  icon: LucideIcon
  enabled?: boolean
  count?: number
  alertCount?: number
  onSelect?: () => void
}

const sectionOf: Record<View, Section> = {
  library: 'primary',
  chat: 'primary',
  voice: 'primary',
  build: 'primary',
  create: 'primary',
  created: 'primary',
  architecture: 'primary',
  history: 'diagnostics',
  operations: 'diagnostics',
  performance: 'primary',
  experiments: 'primary',
  trends: 'primary',
  evaluate: 'primary',
  log: 'diagnostics',
}

export function ChatSidebar({
  title,
  view,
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
  onChat,
  onOpenRecent,
  onView,
  onHistory,
  onHood,
}: {
  title?: string
  view: View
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
  onChat: () => void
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

  const sections: {
    id: Section
    label?: string
    items: Item[]
    hood?: boolean
  }[] = [
    {
      id: 'primary',
      items: [
        {
          view: 'chat',
          label: 'Chat',
          icon: MessageSquare,
          onSelect: onChat,
        },
        {
          view: 'evaluate',
          label: 'Evaluate',
          icon: FlaskConical,
        },
        {
          view: 'library',
          label: 'Agent library',
          icon: Library,
        },
        {
          view: 'architecture',
          label: 'Troubleshoot',
          icon: Network,
          alertCount:
            troubleshootAlertCount > 0 ? troubleshootAlertCount : undefined,
        },
      ],
    },
    {
      id: 'diagnostics',
      label: 'Developer tools',
      hood: true,
      items: [
        { view: 'operations', label: 'Overview', icon: Activity },
        {
          view: 'log',
          label: 'Request log',
          icon: ScrollText,
          count: requestCount,
        },
        ...(historyEnabled
          ? [
              {
                view: 'history' as const,
                label: ownerScoped ? 'Recent chats' : 'Shared history',
                icon: History,
                count: historyCount,
                enabled: !historyBusy,
                onSelect: onHistory,
              },
            ]
          : []),
      ],
    },
  ]
  const current = sectionOf[view]

  function choose(action: () => void) {
    action()
    onCloseMobile?.()
  }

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
        <nav aria-label="Workspace">
          {sections
            .filter(
              (section) => !section.hood || hood || current === section.id,
            )
            .map((section) => (
              <div
                key={section.id}
                className="nav-section"
                role={section.label ? 'group' : undefined}
                aria-labelledby={
                  section.label ? `nav-section-${section.id}` : undefined
                }
                data-active={current === section.id ? 'true' : undefined}
              >
                {section.label && (
                  <div
                    className="nav-section-label"
                    id={`nav-section-${section.id}`}
                  >
                    {section.label}
                  </div>
                )}
                {section.items.map((item) => {
                  const Icon = item.icon
                  const button = (
                    <button
                      key={item.view}
                      disabled={item.enabled === false}
                      aria-current={
                        item.view === activeNavItem(view) ? 'page' : undefined
                      }
                      onClick={() =>
                        choose(item.onSelect ?? (() => onView(item.view)))
                      }
                      title={item.label}
                    >
                      <span className="nav-icon" aria-hidden="true">
                        <Icon size={16} />
                      </span>
                      <span>{item.label}</span>
                      {item.alertCount !== undefined && item.alertCount > 0 ? (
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
                  if (item.view !== 'chat') return button
                  const recents = recentChats.slice(0, recentChatLimit)
                  return (
                    <div key={item.view} className="nav-chat-group">
                      <div className="nav-chat-row">
                        {button}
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
                                aria-current={
                                  chat.id === activeChatId ? 'true' : undefined
                                }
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
                })}
              </div>
            ))}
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
              <small>{hood ? 'Overview, request log & history' : 'Off'}</small>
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
