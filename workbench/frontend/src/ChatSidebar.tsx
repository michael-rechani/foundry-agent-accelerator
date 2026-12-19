import { useEffect } from 'react'
import {
  Activity,
  FlaskConical,
  History,
  Layers3,
  MessageSquare,
  Network,
  Plus,
  ScrollText,
  Wand2,
  X,
  type LucideIcon,
} from 'lucide-react'
import { FoundryLink } from './FoundryLink'
import { buildViews, tryViews } from './navigation'

export type View =
  | 'chat'
  | 'voice'
  | 'build'
  | 'create'
  | 'created'
  | 'operations'
  | 'architecture'
  | 'performance'
  | 'experiments'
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
  current?: boolean
  onSelect?: () => void
}

const sectionOf: Record<View, Section> = {
  chat: 'primary',
  voice: 'primary',
  build: 'primary',
  create: 'primary',
  created: 'primary',
  architecture: 'primary',
  history: 'diagnostics',
  operations: 'diagnostics',
  performance: 'diagnostics',
  experiments: 'diagnostics',
  log: 'diagnostics',
}

export function ChatSidebar({
  title,
  view,
  historyEnabled,
  ownerScoped = false,
  busy,
  historyBusy,
  createdCount,
  historyCount,
  requestCount,
  troubleshootAlertCount = 0,
  hood,
  foundryPortal,
  mobileOpen = false,
  onCloseMobile,
  onNewChat,
  onTry,
  onBuild,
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
  createdCount?: number
  historyCount?: number
  requestCount: number
  troubleshootAlertCount?: number
  hood: boolean
  foundryPortal?: string | null
  mobileOpen?: boolean
  onCloseMobile?: () => void
  onNewChat: () => void
  onTry: () => void
  onBuild: () => void
  onView: (view: View) => void
  onHistory: () => void
  onHood: (on: boolean) => void
}) {
  useEffect(() => {
    if (!mobileOpen || !onCloseMobile) return
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onCloseMobile()
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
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
          label: 'Try an agent',
          icon: MessageSquare,
          current: tryViews.includes(view),
          onSelect: onTry,
        },
        {
          view: 'build',
          label: 'Build your own',
          icon: Wand2,
          count: createdCount && createdCount > 0 ? createdCount : undefined,
          current: buildViews.includes(view),
          onSelect: onBuild,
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
      label: 'Diagnostics',
      hood: true,
      items: [
        { view: 'operations', label: 'Overview', icon: Activity },
        { view: 'performance', label: 'Performance & pricing', icon: Activity },
        { view: 'experiments', label: 'Experiments', icon: FlaskConical },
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
          type="button"
          className="sidebar-backdrop"
          aria-label="Close navigation"
          onClick={onCloseMobile}
        />
      )}
      <aside className={`chat-sidebar${mobileOpen ? ' open' : ''}`}>
        <div className="chat-brand-row">
          <div className="chat-brand">
            <span className="brand-mark" aria-hidden="true">
              <Layers3 size={21} />
            </span>
            <span>{title || 'Foundry Agent Lab'}</span>
          </div>
          {onCloseMobile && (
            <button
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
          className="new-chat"
          disabled={busy || historyBusy}
          onClick={() => choose(onNewChat)}
          title="Start a new chat"
        >
          <Plus size={18} />
          <span>New chat</span>
        </button>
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
                  return (
                    <button
                      key={item.view}
                      disabled={item.enabled === false}
                      aria-current={
                        (item.current ?? view === item.view)
                          ? 'page'
                          : undefined
                      }
                      onClick={() =>
                        choose(item.onSelect ?? (() => onView(item.view)))
                      }
                      title={item.label}
                    >
                      <Icon size={18} />
                      <span>{item.label}</span>
                      {item.alertCount !== undefined && item.alertCount > 0 ? (
                        <span
                          className="nav-alert-badge"
                          aria-label={`${item.alertCount} ${item.alertCount === 1 ? 'alert' : 'alerts'}`}
                        >
                          {item.alertCount}
                        </span>
                      ) : item.count !== undefined ? (
                        <small>{item.count}</small>
                      ) : null}
                    </button>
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
              <small>
                {hood ? 'Overview, pricing & logs' : 'Hidden in showcase view'}
              </small>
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
