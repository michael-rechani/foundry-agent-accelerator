import { useEffect } from 'react'
import {
  Activity,
  AudioLines,
  Blocks,
  Bot,
  FileCheck2,
  FolderOpen,
  History,
  Layers3,
  MessageSquare,
  Network,
  Plus,
  ScrollText,
  X,
  type LucideIcon,
} from 'lucide-react'
import { FoundryLink } from './FoundryLink'
import { libraryViews } from './navigation'

export type View =
  | 'projects'
  | 'library'
  | 'explore'
  | 'addons'
  | 'chat'
  | 'voice'
  | 'catalog'
  | 'operations'
  | 'architecture'
  | 'performance'
  | 'log'
  | 'history'
  | 'reviews'
  | 'create'
  | 'created'

export type Section = 'primary' | 'operations' | 'more'

type Item = {
  view: View
  label: string
  icon: LucideIcon
  enabled?: boolean
  count?: number
  current?: boolean
  onSelect?: () => void
}

const sectionOf: Record<View, Section> = {
  chat: 'primary',
  voice: 'primary',
  library: 'primary',
  catalog: 'primary',
  create: 'primary',
  created: 'primary',
  explore: 'primary',
  reviews: 'primary',
  history: 'primary',
  operations: 'operations',
  architecture: 'operations',
  performance: 'operations',
  log: 'operations',
  projects: 'more',
  addons: 'more',
}

export function ChatSidebar({
  title,
  view,
  historyEnabled,
  ownerScoped = false,
  busy,
  historyBusy,
  libraryCount,
  historyCount,
  requestCount,
  hood,
  foundryPortal,
  mobileOpen = false,
  onCloseMobile,
  onNewChat,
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
  libraryCount?: number
  historyCount?: number
  requestCount: number
  hood: boolean
  foundryPortal?: string | null
  mobileOpen?: boolean
  onCloseMobile?: () => void
  onNewChat: () => void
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
        { view: 'chat', label: 'Chat', icon: MessageSquare },
        {
          view: 'library',
          label: 'Agents',
          icon: Bot,
          count: libraryCount,
          current: libraryViews.includes(view),
        },
        { view: 'voice', label: 'Voice Live', icon: AudioLines },
        // Reviews are reached only from /#reviews or a saved-review link.
        ...(view === 'reviews'
          ? [
              {
                view: 'reviews' as const,
                label: 'Document reviews',
                icon: FileCheck2,
              },
            ]
          : []),
        {
          view: 'history',
          label: ownerScoped ? 'Saved history' : 'Shared history',
          icon: History,
          count: historyCount,
          enabled: historyEnabled && !historyBusy,
          onSelect: onHistory,
        },
      ],
    },
    {
      id: 'operations',
      label: 'Operations',
      hood: true,
      items: [
        { view: 'operations', label: 'Overview', icon: Activity },
        { view: 'architecture', label: 'Architecture', icon: Network },
        { view: 'performance', label: 'Performance', icon: Activity },
        {
          view: 'log',
          label: 'Request log',
          icon: ScrollText,
          count: requestCount,
        },
      ],
    },
    {
      id: 'more',
      label: 'Workspace tools',
      hood: true,
      items: [
        { view: 'projects', label: 'Projects', icon: FolderOpen },
        { view: 'addons', label: 'Add-ons', icon: Blocks },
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
                      {item.count !== undefined && <small>{item.count}</small>}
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
                {hood
                  ? 'Architecture, latency & logs'
                  : 'Hidden in simple view'}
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
