import {
  AudioLines,
  FlaskConical,
  Gauge,
  Library,
  MessageSquare,
  Play,
  Plus,
  TrendingUp,
  Wand2,
} from 'lucide-react'
import type { View } from './ChatSidebar'
import { crumbs } from './navigation'

export function TryModeBar({
  view,
  onView,
}: {
  view: View
  onView: (view: 'chat' | 'voice') => void
}) {
  return (
    <nav className="mode-subbar" aria-label="Chat or voice">
      <div className="mode-subbar-tabs">
        <button
          type="button"
          aria-current={view === 'chat' ? 'page' : undefined}
          onClick={() => onView('chat')}
        >
          <MessageSquare size={15} aria-hidden="true" />
          <span>Chat</span>
        </button>
        <button
          type="button"
          aria-current={view === 'voice' ? 'page' : undefined}
          onClick={() => onView('voice')}
        >
          <AudioLines size={15} aria-hidden="true" />
          <span>Voice Live</span>
        </button>
      </div>
    </nav>
  )
}

export function BuildModeBar({
  view,
  hasDesigner,
  canCreate,
  publishedCount,
  onView,
  onOpenPublished,
}: {
  view: View
  hasDesigner: boolean
  canCreate: boolean
  publishedCount?: number
  onView: (view: 'library' | 'build' | 'create') => void
  onOpenPublished: () => void
}) {
  if (!hasDesigner && !canCreate && publishedCount === undefined) return null
  return (
    <nav className="mode-subbar" aria-label="Agent library">
      <div className="mode-subbar-tabs">
        <button
          type="button"
          aria-current={view === 'library' ? 'page' : undefined}
          onClick={() => onView('library')}
        >
          <Library size={15} aria-hidden="true" />
          <span>Agents</span>
        </button>
        {hasDesigner && (
          <button
            type="button"
            aria-current={view === 'build' ? 'page' : undefined}
            onClick={() => onView('build')}
          >
            <Wand2 size={15} aria-hidden="true" />
            <span>Design in plain English</span>
          </button>
        )}
        {canCreate && (!hasDesigner || view === 'create') && (
          <button
            type="button"
            aria-current={view === 'create' ? 'page' : undefined}
            onClick={() => onView('create')}
          >
            <Plus size={15} aria-hidden="true" />
            <span>{crumbs.create[1]}</span>
          </button>
        )}
        {publishedCount !== undefined && (
          <button
            type="button"
            aria-current={view === 'created' ? 'page' : undefined}
            onClick={onOpenPublished}
          >
            <span>Published</span>
            <small>{publishedCount}</small>
          </button>
        )}
      </div>
    </nav>
  )
}

export function EvaluateModeBar({
  view,
  onView,
}: {
  view: View
  onView: (view: 'evaluate' | 'experiments' | 'trends' | 'performance') => void
}) {
  return (
    <nav className="mode-subbar" aria-label="Evaluate">
      <div className="mode-subbar-tabs">
        <button
          type="button"
          aria-current={view === 'evaluate' ? 'page' : undefined}
          onClick={() => onView('evaluate')}
        >
          <Play size={15} aria-hidden="true" />
          <span>{crumbs.evaluate[1]}</span>
        </button>
        <button
          type="button"
          aria-current={view === 'experiments' ? 'page' : undefined}
          onClick={() => onView('experiments')}
        >
          <FlaskConical size={15} aria-hidden="true" />
          <span>{crumbs.experiments[1]}</span>
        </button>
        <button
          type="button"
          aria-current={view === 'trends' ? 'page' : undefined}
          onClick={() => onView('trends')}
        >
          <TrendingUp size={15} aria-hidden="true" />
          <span>{crumbs.trends[1]}</span>
        </button>
        <button
          type="button"
          aria-current={view === 'performance' ? 'page' : undefined}
          onClick={() => onView('performance')}
        >
          <Gauge size={15} aria-hidden="true" />
          <span>{crumbs.performance[1]}</span>
        </button>
      </div>
    </nav>
  )
}
