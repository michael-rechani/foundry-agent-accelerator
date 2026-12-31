import { useEffect, useMemo, useRef, type KeyboardEvent } from 'react'
import { ExportControls } from '../../evaluate-report/ExportMenu'
import { withAgentNames } from '../../agent-names'
import {
  costExplanation,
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
  firstView,
  fitFilters,
  missedBy,
  noFilters,
  repeatsOf,
  sortTests,
  type Column,
  type CompareView,
} from './compare-tests'
import { compareLink } from './compare-link'
import {
  buildComparisonExport,
  comparisonFileName,
  comparisonToHtml,
  comparisonToHtmlArticle,
  comparisonToJson,
  comparisonToMarkdown,
} from './comparison-export'
import { CopyLink } from './CopyLink'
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
  entraSignIn,
}: {
  response: Extract<CompareResponse, { status: 'matched' }>
  names: TestSetNames
  headingRef: HeadingRef
  view: CompareView
  onView: (view: CompareView) => void
  entraSignIn: boolean
}) {
  const { paired, quality, runs } = response
  const report = useMemo(
    () => withAgentNames(response.report),
    [response.report],
  )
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
  const warning = useRef<HTMLParagraphElement>(null)
  // Where the focus goes after a click that swaps the view: its heading, or the row someone came from.
  const focusNext = useRef<{ row?: string } | null>(null)
  // The last link followed here. Each new one to the Table or Side by side starts on its heading.
  const followed = useRef<string[]>(undefined)
  useEffect(() => {
    const opened =
      view.linked !== undefined &&
      view.linked !== followed.current &&
      view.view !== 'summary'
    followed.current = view.linked
    // What a link lost is said above the results, so that comes first.
    if (opened && warning.current) return focusInPane(warning.current, 16)
    const target = opened ? {} : focusNext.current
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
        again under Change runs.
      </p>
    )
  const filters = fitFilters(view.filters, tests.rows)
  const shown = sortTests(filterTests(tests.rows, filters), view.sort)
  // A link's filter these tests don't have was left off, which has to be said.
  const unused = view.linked
    ? [
        ...new Set([
          ...view.linked,
          ...(filters.category !== view.filters.category
            ? ['the category filter']
            : []),
          ...(filters.check !== view.filters.check
            ? ['the failed check filter']
            : []),
        ]),
      ]
    : []
  // The test and repeat on screen, or what a link asked for while that is still the view.
  const open = shown.find((row) => row.key === view.test) ?? shown[0]
  const asked = view.linked !== undefined && view.test !== ''
  const link = compareLink(
    report.configs.map((config) => config.id),
    report.baseline_config_id,
    {
      ...view,
      compared: comparedId,
      filters,
      test: asked ? view.test : (open?.key ?? ''),
      repeat:
        asked ||
        (open &&
          view.repeat !== undefined &&
          repeatsOf(open).includes(view.repeat))
          ? view.repeat
          : undefined,
    },
  )

  const change = (next: Partial<CompareView>, focus?: { row?: string }) => {
    if (focus) focusNext.current = focus
    onView({ ...view, filters, linked: undefined, ...next })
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
      {unused.length > 0 && (
        <p role="alert" className="ev-problem" ref={warning} tabIndex={-1}>
          Part of this link couldn’t be used: {unused.join(', ')}. Everything
          else is shown as linked.
        </p>
      )}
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
        <div className="cmp-tabs-row">
          <div
            className="cmp-tabs"
            role="tablist"
            aria-label="Comparison views"
          >
            {tabs.map((tab) => (
              <button
                key={tab.id}
                type="button"
                role="tab"
                id={`cmp-tab-${tab.id}`}
                aria-selected={view.view === tab.id}
                aria-controls="cmp-view-panel"
                tabIndex={view.view === tab.id ? 0 : -1}
                onClick={() => view.view !== tab.id && change({ view: tab.id })}
                onKeyDown={arrow}
              >
                {tab.label}
              </button>
            ))}
          </div>
          <CopyLink
            hash={link.hash}
            leftOut={link.leftOut}
            opened={view.linked !== undefined}
            entraSignIn={entraSignIn}
          />
        </div>
      </div>
      <div
        id="cmp-view-panel"
        ref={panel}
        role="tabpanel"
        aria-labelledby={`cmp-tab-${view.view}`}
      >
        {view.view !== 'summary' && (
          <p className="cmp-quiet cmp-price-basis">
            {costExplanation(delta.comparison?.cost_comparison)}{' '}
            {delta.comparison?.cost_comparison?.status !== 'recorded' &&
              'Per-answer costs are hidden. See Summary for the original estimates.'}
          </p>
        )}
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
            hidden={view.hidden}
            baselineLabel={baseline.label}
            comparedLabel={compared.label}
            onFilters={(filters) => change({ filters })}
            onClear={() => change({ filters: noFilters }, {})}
            onSort={(sort) => change({ sort })}
            onColumns={(hidden) =>
              // A hidden column can't stay the sorted one.
              change({
                hidden,
                sort: hidden.includes(view.sort.by as Column)
                  ? firstView.sort
                  : view.sort,
              })
            }
            onOpen={(test) =>
              change({ view: 'side', test, repeat: undefined }, {})
            }
          />
        )}
        {view.view === 'side' && (
          <SideBySide
            report={report}
            origin={origin}
            all={tests.rows}
            shown={shown}
            filters={filters}
            test={view.test}
            repeat={view.repeat}
            baseline={baseline}
            compared={compared}
            onTest={(test) => change({ test, repeat: undefined })}
            onRepeat={(repeat) => change({ repeat })}
            onClear={() => change({ filters: noFilters }, {})}
            onTable={(row) => change({ view: 'table' }, { row })}
            linked={view.linked !== undefined}
            onShow={(test, clear) =>
              change(
                {
                  test,
                  repeat: undefined,
                  filters: clear ? noFilters : filters,
                },
                {},
              )
            }
          />
        )}
      </div>
      <ExportControls
        title="Share this comparison"
        scope="Every compared run is included with its verdict."
        build={(includeNames) => {
          // Redaction and JSON use the recorded report; only copies with names read by a person are renamed.
          const options = { includeNames, origin }
          const raw = buildComparisonExport(response.report, paired, options)
          const doc = includeNames
            ? buildComparisonExport(report, paired, options)
            : raw
          return {
            fileName: (extension) => comparisonFileName(doc, extension),
            article: () => comparisonToHtmlArticle(doc),
            html: (css) => comparisonToHtml(doc, css),
            markdown: () => comparisonToMarkdown(doc),
            json: () => comparisonToJson(raw),
          }
        }}
      />
    </div>
  )
}
