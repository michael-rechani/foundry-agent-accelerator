import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { CircleAlert, RefreshCw } from 'lucide-react'
import {
  facetKeys,
  filterTemplates,
  liveFacets,
  toggleFacet,
  type FacetKey,
  type LibraryTemplate,
  type Selection,
} from './library-catalog'
import type { LibraryCatalogState } from './library-catalog-client'
import type { LibraryTab, ReadyAgent } from './library-helpers'
import { LibraryBrowse } from './LibraryBrowse'
import { LibraryDetail } from './LibraryDetail'
import { LibraryLoading } from './LibraryLoading'
import { useScorecards } from './scorecards-client'
import { useLibraryViewMode } from './use-library-view-mode'
import type { Agent, CreationCapability } from './workspace-config'
import './library.css'

export type { ReadyAgent }

export function AgentLibrary({
  active,
  inLibrary,
  library,
  capability,
  readyAgentFor,
  previewFor,
  foundryPortal,
  busy,
  onCreate,
  onOpenCreate,
  onDemos,
  onTest,
  onCustomize,
  onImportFile,
  onOpen,
  finder,
  guide,
}: {
  active: boolean
  // True on any library tab. Leaving them all puts this page back on Browse.
  inLibrary: boolean
  library: LibraryCatalogState
  capability?: CreationCapability
  readyAgentFor: (templateId: string) => ReadyAgent | undefined
  previewFor: (templateId: string) => Agent | undefined
  foundryPortal?: string | null
  busy: boolean
  onCreate: (templateId: string) => void
  onOpenCreate?: () => void
  onDemos?: () => void
  onTest: (agent: Agent, input: string) => void
  onCustomize?: (template: LibraryTemplate) => void
  onImportFile?: (file: File) => void
  onOpen?: (label: string) => void
  // The "what are you trying to do?" box shown at the top of Browse.
  finder?: ReactNode
  // Collapsible Lab capabilities guide shown in the Library header.
  guide?: ReactNode
}) {
  const { catalog, error } = library
  const [query, setQuery] = useState('')
  const [selection, setSelection] = useState<Selection>({})
  const [openId, setOpenId] = useState('')
  const [tab, setTab] = useState<LibraryTab>('overview')
  const [notice, setNotice] = useState('')
  const [viewMode, setLibraryView] = useLibraryViewMode()

  // Coming back to "Agents" from Chat or another page shows the list, not
  // the agent that happened to be open last time.
  const [wasInLibrary, setWasInLibrary] = useState(inLibrary)
  if (inLibrary !== wasInLibrary) {
    setWasInLibrary(inLibrary)
    if (!inLibrary) {
      setOpenId('')
      setTab('overview')
      setNotice('')
    }
  }
  useEffect(() => {
    if (!inLibrary) onOpen?.('')
  }, [inLibrary, onOpen])

  const results = useMemo(
    () => (catalog ? filterTemplates(catalog, query, selection) : []),
    [catalog, query, selection],
  )
  const facets = useMemo(
    () => (catalog ? liveFacets(catalog, query, selection) : []),
    [catalog, query, selection],
  )
  const open = catalog?.templates.find((item) => item.id === openId)
  const scorecards = useScorecards(
    active && !!open && (tab === 'results' || tab === 'export'),
  )
  const previewsOn = !!catalog?.templates.some((item) => previewFor(item.id))
  const filtered = !!query.trim() || facetKeys.some((key) => selection[key])

  if (!active) return null

  function toggle(key: FacetKey, id: string) {
    setSelection((current) => toggleFacet(current, key, id))
  }

  function show(id: string) {
    setOpenId(id)
    setTab('overview')
    setNotice('')
    onOpen?.(catalog?.templates.find((item) => item.id === id)?.label ?? '')
    document.querySelector('.library-view')?.scrollTo({ top: 0 })
  }

  function clearFilters() {
    setQuery('')
    setSelection({})
  }

  return (
    <main className="secondary-view library-view">
      {error && (
        <div className="section-heading">
          <h1>Agent library</h1>
        </div>
      )}
      {error ? (
        <div className="library-error" role="alert">
          <CircleAlert size={18} />
          <p>{error}</p>
          <button type="button" onClick={library.retry}>
            <RefreshCw size={15} /> Retry
          </button>
          {onDemos && (
            <button type="button" className="inline-link" onClick={onDemos}>
              Try a guided demo
            </button>
          )}
        </div>
      ) : !catalog ? (
        <LibraryLoading onDemos={onDemos} finder={finder} />
      ) : open ? (
        <LibraryDetail
          template={open}
          tab={tab}
          scorecards={scorecards}
          capability={capability}
          foundryPortal={foundryPortal}
          ready={readyAgentFor(open.id)}
          preview={previewFor(open.id)}
          busy={busy}
          notice={notice}
          onTab={setTab}
          onBack={() => {
            setOpenId('')
            setNotice('')
            onOpen?.('')
          }}
          onCreate={() => onCreate(open.id)}
          onTest={onTest}
          onCustomize={onCustomize ? () => onCustomize(open) : undefined}
          onNotice={setNotice}
        />
      ) : (
        <LibraryBrowse
          catalog={catalog}
          results={results}
          facets={facets}
          query={query}
          selection={selection}
          filtered={filtered}
          viewMode={viewMode}
          previewsOn={previewsOn}
          busy={busy}
          readyAgentFor={readyAgentFor}
          previewFor={previewFor}
          onQuery={setQuery}
          onToggle={toggle}
          onClear={clearFilters}
          onViewMode={setLibraryView}
          onShow={show}
          onTest={onTest}
          onImportFile={onImportFile}
          onOpenCreate={onOpenCreate}
          onDemos={onDemos}
          finder={finder}
          guide={guide}
        />
      )}
    </main>
  )
}
