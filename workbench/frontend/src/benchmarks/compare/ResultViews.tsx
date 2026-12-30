import { useEffect, useMemo, useRef, type KeyboardEvent } from 'react'
import { ExportControls } from '../../evaluate-report/ExportMenu'
import {
  deltaRows,
  setupMetrics,
  testSetName,
  type CompareResponse,
  type TestSetNames,
} from './compare-model'
import {
  comparedRun,
  compareTests,
  filterTests,
  fitFilters,
  missedBy,
  noFilters,
  sortTests,
  type CompareView,
} from './compare-tests'
import {
  buildComparisonExport,
  comparisonFileName,
  comparisonToHtml,
  comparisonToHtmlArticle,
  comparisonToJson,
  comparisonToMarkdown,
} from './comparison-export'
import { focusInPane, type HeadingRef } from './focus-in-pane'
import { SideBySide } from './SideBySide'
import { SummaryView } from './SummaryView'
import { TestTable } from './TestTable'

const tabs: { id: CompareView['view']; label: string }[] = [
  { id: 'summary', label: 'Summary' },
  { id: 'table', label: 'Table' },
  { id: 'side', label: 'Side by side' },
]

// The results of one comparison: Summary, Table and Side by side over the same runs and rules.
export function ResultViews({
  response,
  names,
  headingRef,
  view,
  onView,
}: {
  response: Extract<CompareResponse, { status: 'matched' }>
  names: TestSetNames
  headingRef: HeadingRef
  view: CompareView
  onView: (view: CompareView) => void
}) {
  const { report, paired, quality, runs } = response
  const origin = report.origin ?? 'lab'
  const metrics = useMemo(() => setupMetrics(report), [report])
  const deltas = useMemo(() => deltaRows(report, paired), [report, paired])
  const testsByRun = useMemo(
    () =>
      new Map(
        deltas.map((row) => [
          row.id,
          compareTests(report, report.baseline_config_id, row.id),
        ]),
      ),
    [report, deltas],
  )
  const panel = useRef<HTMLDivElement>(null)
  // Where the focus goes after a click that swaps the view: its heading, or the row someone came from.
  const focusNext = useRef<{ row?: string } | null>(null)
  useEffect(() => {
    const target = focusNext.current
    focusNext.current = null
    if (!target || !panel.current) return
    const row =
      target.row &&
      panel.current.querySelector<HTMLElement>(
        `[data-test-row="${CSS.escape(target.row)}"]`,
      )
    if (row) focusInPane(row, 160)
    else {
      const heading = panel.current.querySelector<HTMLElement>('h2')
      if (heading) focusInPane(heading, 16, panel.current)
    }
  }, [view])

  const comparedId = comparedRun(report, view.compared)
  const baseline = metrics.find((row) => row.baseline)
  const compared = metrics.find((row) => row.id === comparedId)
  const delta = deltas.find((row) => row.id === comparedId)
  const tests = testsByRun.get(comparedId)
  if (!baseline || !compared || !delta || !tests)
    return (
      <p role="alert" className="ev-problem">
        This comparison has no run to show against the baseline. Pick the runs
        again above.
      </p>
    )
  const filters = fitFilters(view.filters, tests.rows)
  const shown = sortTests(filterTests(tests.rows, filters), view.sort)

  const change = (next: Partial<CompareView>, focus?: { row?: string }) => {
    if (focus) focusNext.current = focus
    onView({ ...view, filters, ...next })
  }
  const arrow = (event: KeyboardEvent<HTMLButtonElement>) => {
    const from = tabs.findIndex((tab) => tab.id === view.view)
    const to =
      event.key === 'ArrowRight'
        ? (from + 1) % tabs.length
        : event.key === 'ArrowLeft'
          ? (from + tabs.length - 1) % tabs.length
          : event.key === 'Home'
            ? 0
            : event.key === 'End'
              ? tabs.length - 1
              : -1
    if (to < 0) return
    event.preventDefault()
    document.getElementById(`cmp-tab-${tabs[to].id}`)?.focus()
    change({ view: tabs[to].id })
  }

  return (
    <div className="cmp-results">
      <div className="cmp-bar-top">
        <p className="cmp-context">
          {metrics.length} runs of{' '}
          <strong>{testSetName(report.dataset.id, names)}</strong>, judged
          against the baseline, <strong>{baseline.label}</strong>
        </p>
        {deltas.length > 1 && (
          <fieldset className="cmp-against">
            <legend>Compare the baseline with</legend>
            <div>
              {deltas.map((row) => (
                <label key={row.id}>
                  <input
                    type="radio"
                    name="cmp-compared-run"
                    checked={row.id === comparedId}
                    onChange={() =>
                      change({ compared: row.id, repeat: undefined })
                    }
                  />
                  <strong>{row.label}</strong>
                  <small>{row.verdictLabel}</small>
                </label>
              ))}
            </div>
          </fieldset>
        )}
        <div className="cmp-tabs" role="tablist" aria-label="Comparison views">
          {tabs.map((tab) => (
            <button
              key={tab.id}
              type="button"
              role="tab"
              id={`cmp-tab-${tab.id}`}
              aria-selected={view.view === tab.id}
              aria-controls="cmp-view-panel"
              tabIndex={view.view === tab.id ? 0 : -1}
              onClick={() => change({ view: tab.id })}
              onKeyDown={arrow}
            >
              {tab.label}
            </button>
          ))}
        </div>
      </div>
      <div
        id="cmp-view-panel"
        ref={panel}
        role="tabpanel"
        aria-labelledby={`cmp-tab-${view.view}`}
      >
        {view.view === 'summary' && (
          <SummaryView
            report={report}
            runs={runs}
            quality={quality}
            metrics={metrics}
            deltas={deltas}
            delta={delta}
            baseline={baseline}
            compared={compared}
            changes={tests}
            missed={(row) => {
              const rows = (testsByRun.get(row.id) ?? tests).rows
              return rows.filter((test) =>
                missedBy(test[row.baseline ? 'baseline' : 'compared']),
              ).length
            }}
            headingRef={headingRef}
            onOpen={(filters, run) =>
              change(
                {
                  view: 'table',
                  filters: { ...noFilters, ...filters },
                  compared: run ?? comparedId,
                },
                {},
              )
            }
          />
        )}
        {view.view === 'table' && (
          <TestTable
            report={report}
            origin={origin}
            tests={tests.rows}
            missing={tests.missing}
            shown={shown}
            filters={filters}
            sort={view.sort}
            baselineLabel={baseline.label}
            comparedLabel={compared.label}
            onFilters={(filters) => change({ filters })}
            onClear={() => change({ filters: noFilters }, {})}
            onSort={(sort) => change({ sort })}
            onOpen={(test) =>
              change({ view: 'side', test, repeat: undefined }, {})
            }
          />
        )}
        {view.view === 'side' && (
          <SideBySide
            report={report}
            origin={origin}
            shown={shown}
            filters={filters}
            test={view.test}
            repeat={view.repeat}
            baseline={baseline}
            compared={compared}
            onTest={(test) => change({ test, repeat: undefined })}
            onRepeat={(repeat) => change({ repeat })}
            onTable={(row) => change({ view: 'table' }, { row })}
            onClear={() => change({ filters: noFilters }, {})}
          />
        )}
      </div>
      <ExportControls
        title="Share this comparison"
        scope="Every compared run is included with its verdict."
        build={(includeNames) => {
          const doc = buildComparisonExport(report, paired, {
            includeNames,
            origin,
          })
          return {
            fileName: (extension) => comparisonFileName(doc, extension),
            article: () => comparisonToHtmlArticle(doc),
            html: (css) => comparisonToHtml(doc, css),
            markdown: () => comparisonToMarkdown(doc),
            json: () => comparisonToJson(doc),
          }
        }}
      />
    </div>
  )
}
