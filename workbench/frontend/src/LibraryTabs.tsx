import { Plus, Sparkles } from 'lucide-react'
import type { View } from './ChatSidebar'

export function LibraryTabs({
  view,
  libraryCount,
  readyCount,
  madeCount,
  canCreate = false,
  onView,
  onOpenMade,
}: {
  view: View
  libraryCount?: number
  readyCount: number
  madeCount?: number
  canCreate?: boolean
  onView: (view: View) => void
  onOpenMade?: () => void
}) {
  const tabs: {
    view: View
    label: string
    count?: number
    hint?: string
    covers: View[]
    onClick?: () => void
  }[] = [
    {
      view: 'library',
      label: 'Library',
      count: libraryCount,
      hint: 'Browse templates, test with sample data, or create your own copy.',
      covers: ['library'],
    },
    {
      view: 'catalog',
      label: 'Ready to chat',
      count: readyCount,
      hint: 'Agents ready to open in Chat right now.',
      covers: ['catalog'],
    },
    ...(madeCount !== undefined
      ? [
          {
            view: 'created' as const,
            label: 'Made in this Lab',
            count: madeCount,
            hint: 'Agents created and published in this Lab.',
            covers: ['created' as const],
            onClick: onOpenMade,
          },
        ]
      : []),
  ]

  return (
    <nav className="library-switch" aria-label="Agents">
      <div className="library-switch-tabs">
        {tabs.map((tab) => (
          <button
            key={tab.view}
            type="button"
            title={tab.hint}
            aria-current={tab.covers.includes(view) ? 'page' : undefined}
            onClick={tab.onClick ?? (() => onView(tab.view))}
          >
            {tab.label}
            {tab.count !== undefined && <small>{tab.count}</small>}
          </button>
        ))}
      </div>
      <div className="library-switch-actions">
        <button
          type="button"
          className="library-switch-link"
          aria-current={view === 'explore' ? 'page' : undefined}
          onClick={() => onView('explore')}
        >
          <Sparkles size={14} aria-hidden="true" />
          <span>Guided demos</span>
        </button>
        {canCreate && (
          <button
            type="button"
            className="library-switch-create"
            aria-current={view === 'create' ? 'page' : undefined}
            onClick={() => onView('create')}
          >
            <Plus size={15} aria-hidden="true" />
            <span>Create agent</span>
          </button>
        )}
      </div>
    </nav>
  )
}
