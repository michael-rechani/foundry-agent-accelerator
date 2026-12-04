import type { ReactNode } from 'react'
import type {
  FacetKey,
  LibraryCatalog,
  LibraryTemplate,
  LiveFacet,
  Selection,
} from './library-catalog'
import {
  runTemplateChat,
  storesOpenChat,
  type LibraryViewMode,
  type ReadyAgent,
} from './library-helpers'
import { LibraryCard } from './LibraryCards'
import {
  ClearFiltersButton,
  LibraryEmpty,
  LibraryResultsToolbar,
  LibrarySearch,
} from './LibraryControls'
import { FacetMenus } from './LibraryFilters'
import { LibraryHero } from './LibraryHero'
import { LibraryList } from './LibraryList'
import type { Agent } from './workspace-config'

// The landing page of the library: compact header, single horizontal filter
// strip, and full-width catalog as cards or a list.
export function LibraryBrowse({
  catalog,
  results,
  facets,
  query,
  selection,
  filtered,
  viewMode,
  busy,
  readyAgentFor,
  previewFor,
  onQuery,
  onToggle,
  onClear,
  onViewMode,
  onShow,
  onTest,
  onImportFile,
  finder,
  guide,
}: {
  catalog: LibraryCatalog
  results: LibraryTemplate[]
  facets: LiveFacet[]
  query: string
  selection: Selection
  filtered: boolean
  viewMode: LibraryViewMode
  previewsOn?: boolean
  busy: boolean
  readyAgentFor: (templateId: string) => ReadyAgent | undefined
  previewFor: (templateId: string) => Agent | undefined
  onQuery: (query: string) => void
  onToggle: (key: FacetKey, id: string) => void
  onClear: () => void
  onViewMode: (viewMode: LibraryViewMode) => void
  onShow: (templateId: string) => void
  onTest: (agent: Agent, input: string) => void
  onImportFile?: (file: File) => void
  onOpenCreate?: () => void
  onDemos?: () => void
  finder?: ReactNode
  guide?: ReactNode
}) {
  return (
    <>
      <LibraryHero
        finder={finder}
        guide={guide}
        onImportFile={onImportFile}
        busy={busy}
      />
      <section
        className="library-browse-shell"
        aria-labelledby="library-results"
      >
        <div
          className="library-filter-strip"
          role="search"
          aria-label="Library filters"
        >
          <LibrarySearch query={query} onQuery={onQuery} />
          <FacetMenus
            catalog={catalog}
            facets={facets}
            selection={selection}
            onToggle={onToggle}
          />
          {filtered && <ClearFiltersButton onClear={onClear} />}
        </div>
        <LibraryResultsToolbar
          shown={results.length}
          total={catalog.templates.length}
          viewMode={viewMode}
          onViewMode={onViewMode}
        />
        {!results.length ? (
          <LibraryEmpty onClear={onClear} />
        ) : viewMode === 'cards' ? (
          <ul className="library-grid">
            {results.map((item) => (
              <li key={item.id}>
                <LibraryCard
                  template={item}
                  ready={!!readyAgentFor(item.id)}
                  onOpen={() => onShow(item.id)}
                />
              </li>
            ))}
          </ul>
        ) : (
          <LibraryList
            templates={results}
            onOpen={onShow}
            actionFor={(template) => {
              const preview = previewFor(template.id)
              const ready = readyAgentFor(template.id)
              const opensChat = storesOpenChat(template, preview, ready)
              return {
                disabled: opensChat && busy,
                label: opensChat ? 'Try in Chat' : 'Open',
                onClick: () =>
                  opensChat
                    ? runTemplateChat(template, preview, ready, onTest)
                    : onShow(template.id),
              }
            }}
          />
        )}
      </section>
    </>
  )
}
