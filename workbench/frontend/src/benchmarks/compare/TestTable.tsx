import { ArrowDown, ArrowUp, ArrowUpDown } from 'lucide-react'
import {
  categoryTitles,
  checkLabels,
  seconds,
  type ExperimentReport,
} from '../../experiments'
import { FailureHeatmap } from '../../evaluate-report/FailureHeatmap'
import type { ReportOrigin } from '../../evaluate-report/report-model'
import {
  activeFilterCount,
  changeCounts,
  changeKinds,
  changeLabels,
  filterTests,
  missedChecks,
  sideResult,
  smallDollars,
  type CheckFilter,
  type Side,
  type SortKey,
  type TestFilters,
  type TestRow,
  type TestSide,
  type TestSort,
} from './compare-tests'
import { Bar, ChangeBadge, RunTag } from './parts'
import { Missing } from './SummaryView'

const categoryName = (category: string) => categoryTitles[category] ?? category

const stateSymbols = { passed: '✓', failed: '×', mixed: '~', unknown: '–' }

function Result({ side }: { side: TestSide }) {
  const checks = [
    ...side.failedChecks.map((check) => checkLabels[check]),
    ...(side.unnamedCheck ? ['Check not recorded'] : []),
  ]
  return (
    <>
      <span className={`cmp-state cmp-state-${side.state}`}>
        <span aria-hidden="true">{stateSymbols[side.state]}</span>{' '}
        {sideResult(side)}
      </span>
      {checks.length > 0 && <small>Missed: {checks.join(', ')}</small>}
      {side.errors > 0 && (
        <small>
          {side.errors} request {side.errors === 1 ? 'error' : 'errors'}
        </small>
      )}
      {side.notRecorded > 0 && <small>{side.notRecorded} not recorded</small>}
    </>
  )
}

function SortHeader({
  by,
  label,
  name,
  sort,
  onSort,
}: {
  by: SortKey
  label: string
  // The full name for screen readers: the column label alone repeats under each group.
  name: string
  sort: TestSort
  onSort: (sort: TestSort) => void
}) {
  const active = sort.by === by
  const Icon = !active ? ArrowUpDown : sort.descending ? ArrowDown : ArrowUp
  return (
    <th
      scope="col"
      aria-sort={
        active ? (sort.descending ? 'descending' : 'ascending') : undefined
      }
    >
      <button
        type="button"
        className="cmp-sort"
        aria-label={`Sort by ${name}`}
        onClick={() =>
          // Slowest and most expensive first; the test order starts from the top.
          onSort({ by, descending: active ? !sort.descending : by !== 'test' })
        }
      >
        {label} <Icon size={13} aria-hidden="true" />
      </button>
    </th>
  )
}

export function TestTable({
  report,
  origin,
  tests,
  missing,
  shown,
  filters,
  sort,
  baselineLabel,
  comparedLabel,
  onFilters,
  onClear,
  onSort,
  onOpen,
}: {
  report: ExperimentReport
  origin: ReportOrigin
  tests: TestRow[]
  missing: number
  // The tests that match the filters, in the chosen order.
  shown: TestRow[]
  filters: TestFilters
  sort: TestSort
  baselineLabel: string
  comparedLabel: string
  onFilters: (filters: TestFilters) => void
  onClear: () => void
  onSort: (sort: TestSort) => void
  onOpen: (test: string) => void
}) {
  const active = activeFilterCount(filters)
  // Each change count follows the other filters, so it is always what a click would show.
  const others = filterTests(tests, { ...filters, change: null })
  const counts = changeCounts(others)
  const categories = [...new Set(tests.map((row) => row.category))].sort(
    (a, b) => categoryName(a).localeCompare(categoryName(b)),
  )
  const checks = missedChecks(tests)
  const longest = (field: 'time' | 'cost') =>
    Math.max(
      0,
      ...tests.flatMap((row) => [
        row.baseline[field] ?? 0,
        row.compared[field] ?? 0,
      ]),
    )
  const slowest = longest('time')
  const dearest = longest('cost')
  const sides: Side[] = ['baseline', 'compared']
  const sideLabel = { baseline: 'Baseline', compared: 'Compared' }
  return (
    <>
      <section className="cmp-section" aria-labelledby="cmp-tests-title">
        <h2 id="cmp-tests-title" tabIndex={-1}>
          Every test
        </h2>
        <p className="cmp-legend">
          <RunTag tone="baseline">Baseline</RunTag> {baselineLabel}
          <RunTag tone="compared">Compared run</RunTag> {comparedLabel}
        </p>
        <div className="cmp-filters">
          <div className="cmp-chips" role="group" aria-label="Changed result">
            <button
              type="button"
              aria-pressed={filters.change === null}
              onClick={() => onFilters({ ...filters, change: null })}
            >
              All <span>{others.length}</span>
            </button>
            {changeKinds.map((change) => (
              <button
                key={change}
                type="button"
                aria-pressed={filters.change === change}
                onClick={() =>
                  onFilters({
                    ...filters,
                    change: filters.change === change ? null : change,
                  })
                }
              >
                {changeLabels[change]} <span>{counts[change]}</span>
              </button>
            ))}
          </div>
          <label className="benchmark-field">
            Category
            <select
              value={filters.category ?? ''}
              onChange={(event) =>
                onFilters({ ...filters, category: event.target.value || null })
              }
            >
              <option value="">All categories</option>
              {categories.map((category) => (
                <option key={category} value={category}>
                  {categoryName(category)}
                </option>
              ))}
            </select>
          </label>
          <label className="benchmark-field">
            Failed check
            <select
              value={filters.check ?? ''}
              onChange={(event) =>
                onFilters({
                  ...filters,
                  check: (event.target.value || null) as CheckFilter | null,
                })
              }
            >
              <option value="">Any check</option>
              {checks.map(({ check }) => (
                <option key={check} value={check}>
                  {check === 'unnamed'
                    ? 'Check not recorded'
                    : checkLabels[check]}
                </option>
              ))}
            </select>
          </label>
          <label className="benchmark-field">
            Missed by
            <select
              value={filters.missedBy ?? ''}
              onChange={(event) =>
                onFilters({
                  ...filters,
                  missedBy: (event.target.value || null) as Side | null,
                })
              }
            >
              <option value="">Either run or none</option>
              <option value="baseline">Baseline</option>
              <option value="compared">Compared run</option>
            </select>
          </label>
        </div>
        <div className="cmp-filter-status">
          <p role="status">
            Showing {shown.length} of {tests.length}{' '}
            {tests.length === 1 ? 'test' : 'tests'}
            {active > 0 &&
              ` · ${active} ${active === 1 ? 'filter' : 'filters'} active`}
          </p>
          {active > 0 && (
            <button type="button" className="ev-button" onClick={onClear}>
              Clear
            </button>
          )}
        </div>
        {missing > 0 && <Missing rows={tests.length} missing={missing} />}
        {shown.length === 0 ? (
          <div className="benchmark-empty">
            <h3>
              {tests.length
                ? 'No tests match these filters'
                : 'This comparison has no test-by-test results'}
            </h3>
            <p>
              {tests.length
                ? 'Clear the filters to see every test again.'
                : 'The saved reports hold only totals, so there are no tests to list. The Summary still applies.'}
            </p>
          </div>
        ) : (
          <div className="cmp-scroll">
            <table
              className="cmp-table cmp-tests"
              aria-labelledby="cmp-tests-title"
            >
              <thead>
                <tr>
                  <th scope="colgroup" colSpan={2}>
                    <span className="visually-hidden">Test and change</span>
                  </th>
                  <th scope="colgroup" colSpan={2}>
                    Result
                  </th>
                  <th scope="colgroup" colSpan={2}>
                    Typical reply time
                  </th>
                  <th scope="colgroup" colSpan={2}>
                    Est. cost per answer
                  </th>
                </tr>
                <tr>
                  <SortHeader
                    by="test"
                    label="Test"
                    name="test order"
                    sort={sort}
                    onSort={onSort}
                  />
                  <th scope="col">Change</th>
                  {sides.map((side) => (
                    <th key={side} scope="col">
                      {sideLabel[side]}
                    </th>
                  ))}
                  {(['time', 'cost'] as const).flatMap((field) =>
                    sides.map((side) => (
                      <SortHeader
                        key={`${side}-${field}`}
                        by={`${side}-${field}`}
                        label={sideLabel[side]}
                        name={`${sideLabel[side].toLowerCase()} ${field}`}
                        sort={sort}
                        onSort={onSort}
                      />
                    )),
                  )}
                </tr>
              </thead>
              <tbody>
                {shown.map((row) => (
                  <tr key={row.key}>
                    <th scope="row">
                      <button
                        type="button"
                        className="cmp-count"
                        data-test-row={row.key}
                        aria-label={`Open ${row.caseId} side by side`}
                        onClick={() => onOpen(row.key)}
                      >
                        {row.caseId}
                      </button>
                      <small>{categoryName(row.category)}</small>
                    </th>
                    <td>
                      <ChangeBadge change={row.change} />
                      {row.reason && <small>{row.reason}</small>}
                    </td>
                    {sides.map((side) => (
                      <td key={side}>
                        <Result side={row[side]} />
                      </td>
                    ))}
                    {sides.map((side) => (
                      <td key={`${side}-time`}>
                        {row[side].time === null
                          ? 'Not recorded'
                          : seconds(row[side].time)}
                        <Bar value={row[side].time} max={slowest} tone={side} />
                      </td>
                    ))}
                    {sides.map((side) => (
                      <td key={`${side}-cost`}>
                        {row[side].cost === null
                          ? 'Not recorded'
                          : smallDollars(row[side].cost)}
                        <Bar value={row[side].cost} max={dearest} tone={side} />
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <p className="cmp-quiet">
          Time is the median and cost the average over a test’s answered
          attempts. Bars share one scale across every test.
        </p>
      </section>
      <details className="cmp-attempts">
        <summary>Every attempt of every run, as a heatmap</summary>
        <FailureHeatmap report={report} origin={origin} />
      </details>
    </>
  )
}
