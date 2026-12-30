import {
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
} from 'react'
import { deleteKeptText, readKeptText, type KeptText } from '../evaluate-client'
import {
  categoryTitles,
  checkLabels,
  dollars,
  evidenceWords,
  NOT_MEASURED,
  OUTCOMES,
  outcomeLabels,
  seconds,
  whole,
  type ExperimentReport,
} from '../experiments'
import { caseForHash } from '../navigation'
import { useModalDialog } from '../use-modal-dialog'
import {
  caseHeatmap,
  failureClass,
  heatmapNextStep,
  heatmapRollup,
  isHeatmapError,
  type HeatmapCell,
  type HeatmapColumn,
  type HeatmapOutcome,
  type HeatmapRow,
  type ReportOrigin,
} from './report-model'
import './failure-heatmap.css'

const outcomes = [...OUTCOMES, 'not_checked'] as const
const labels = { ...outcomeLabels, not_checked: 'Not checked / not recorded' }
const symbols: Record<HeatmapOutcome, string> = {
  passed: '✓',
  failed_check: '×',
  blocked_content_filter: '■',
  unanswered: '○',
  error_timeout: 'T',
  error_incomplete: 'I',
  error_unreachable: 'U',
  not_checked: '–',
}
const categoryLabel = (category: string) => categoryTitles[category] ?? category
const repeatLabel = (repeat: number | null) =>
  repeat === null ? 'Repeat not recorded' : `Repeat ${repeat}`
const columnLabel = (column: HeatmapColumn) =>
  `${column.config.label}, ${repeatLabel(column.repeat)}`

export function Mark({ outcome }: { outcome: HeatmapOutcome }) {
  return (
    <span className={`ev-heat-mark ev-heat-${outcome}`} aria-hidden="true">
      {symbols[outcome]}
    </span>
  )
}

type Kept =
  | { state: 'loading' }
  | { state: 'ready'; text: KeptText }
  | { state: 'gone' }
  | { state: 'deleted' }
  | { state: 'error' }

// The run owner's kept question and answer text. Nobody else gets it from the Lab, and it never enters the report.
// It leaves this page's memory at its expiry, like it does on the server.
const keptExpired = (text: KeptText) =>
  !(Date.parse(text.expiresAt) > Date.now())

function useKeptText(runId: string) {
  const [kept, setKept] = useState<Kept>({ state: 'loading' })
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    if (!runId) return
    const abort = new AbortController()
    readKeptText(runId, abort.signal)
      .then((text) =>
        setKept(
          text && !keptExpired(text)
            ? { state: 'ready', text }
            : { state: 'gone' },
        ),
      )
      .catch(() => {
        if (!abort.signal.aborted) setKept({ state: 'error' })
      })
    return () => abort.abort()
  }, [runId, attempt])
  const expiresAt = kept.state === 'ready' ? kept.text.expiresAt : ''
  useEffect(() => {
    if (!expiresAt) return
    const timer = window.setTimeout(
      () => setKept({ state: 'gone' }),
      Math.max(0, Date.parse(expiresAt) - Date.now()),
    )
    return () => window.clearTimeout(timer)
  }, [expiresAt])
  const retry = () => {
    setKept({ state: 'loading' })
    setAttempt((value) => value + 1)
  }
  // Checked again on every render, so a reopened drawer never shows text past its expiry.
  const current: Kept =
    kept.state === 'ready' && keptExpired(kept.text) ? { state: 'gone' } : kept
  return { kept: current, setKept, retry }
}

function KeptCaseText({
  caseId,
  repeat,
  kept,
  onDelete,
  onRetry,
}: {
  caseId: string
  repeat: number | null
  kept: Kept
  onDelete: () => void
  onRetry: () => void
}) {
  if (kept.state === 'loading')
    return <p className="ev-quiet">Loading your kept text…</p>
  if (kept.state === 'error')
    return (
      <p className="ev-quiet">
        Your kept text did not load.{' '}
        <button type="button" className="ev-button" onClick={onRetry}>
          Try again
        </button>
      </p>
    )
  if (kept.state === 'deleted')
    return <p className="ev-quiet">You deleted the kept text for this run.</p>
  if (kept.state === 'gone')
    return (
      <p className="ev-quiet">
        Text not available. Kept text is shown only to the person who ran the
        check, and is dropped when it expires, is deleted or the Lab restarts.
      </p>
    )
  // With repeats, each cell is one attempt: match its repeat as well as its case.
  const found = kept.text.cases.find(
    (item) => item.caseId === caseId && item.repeat === (repeat ?? 1),
  )
  const until = new Date(kept.text.expiresAt).toLocaleString()
  return (
    <>
      {found ? (
        <dl className="ev-heat-evidence">
          <dt>Question</dt>
          <dd>{found.question ?? 'No question text was kept'}</dd>
          <dt>Answer</dt>
          <dd>{found.answer ?? 'No answer came back'}</dd>
        </dl>
      ) : (
        <p className="ev-quiet">No text was kept for this case.</p>
      )}
      <p className="ev-quiet ev-heat-kept-note">
        Only you can see this text. It is kept in memory until {until} and is
        never saved, exported or shown in presentations.
      </p>
      <button type="button" className="ev-button" onClick={onDelete}>
        Delete kept text
      </button>
    </>
  )
}

export function CaseDrawer({
  row,
  cell,
  column,
  report,
  origin,
  kept,
  onDeleteKept,
  onRetryKept,
  onClose,
}: {
  row: HeatmapRow
  cell: HeatmapCell
  column: HeatmapColumn
  report: ExperimentReport
  origin: ReportOrigin | null
  kept: Kept | null
  onDeleteKept: () => void
  onRetryKept: () => void
  onClose: () => void
}) {
  const title = useId()
  const dialog = useRef<HTMLDialogElement>(null)
  useModalDialog(dialog)
  const { outcome, measurement } = cell
  const failure = failureClass(outcome)
  const text = origin === 'reference' ? measurement?.recordedText : undefined
  return (
    <dialog
      className="ev-heat-drawer"
      ref={dialog}
      aria-labelledby={title}
      onCancel={(event) => {
        event.preventDefault()
        onClose()
      }}
    >
      <header>
        <div>
          <h3 id={title}>Case details: {row.caseId}</h3>
          <p>
            {categoryLabel(row.category)} · {columnLabel(column)}
          </p>
        </div>
        <button type="button" className="ev-button" onClick={onClose}>
          Close
        </button>
      </header>
      <dl>
        <dt>Outcome</dt>
        <dd>
          <Mark outcome={outcome} /> {labels[outcome]}
        </dd>
        <dt>Failure class</dt>
        <dd>
          {failure.label}
          {failure.note && (
            <span className="ev-heat-note ev-quiet">{failure.note}</span>
          )}
        </dd>
        <dt>Evidence class</dt>
        <dd>
          {report.evidence_class
            ? evidenceWords[report.evidence_class]
            : 'Not recorded'}
        </dd>
        <dt>Latency</dt>
        <dd>{seconds(measurement?.latency_s ?? null)}</dd>
        <dt>Input / output tokens</dt>
        <dd>
          {whole(measurement?.input_tokens ?? null)} /{' '}
          {whole(measurement?.output_tokens ?? null)}
        </dd>
        <dt>Cost estimate</dt>
        <dd>
          {dollars(
            measurement?.cost_usd ?? null,
            measurement?.cost_usd && measurement.cost_usd < 0.001 ? 6 : 3,
          )}
        </dd>
        <dt>Tool calls</dt>
        <dd>
          {measurement?.tool_calls === undefined
            ? NOT_MEASURED
            : whole(measurement.tool_calls)}
        </dd>
      </dl>
      <h4>Checks</h4>
      {cell.reason && <p className="ev-heat-reason">{cell.reason}</p>}
      {measurement?.checks ? (
        <ul className="ev-heat-checks">
          {measurement.checks.map((item) => (
            <li key={item.check}>
              <Mark outcome={item.passed ? 'passed' : 'failed_check'} />{' '}
              {checkLabels[item.check]}:{' '}
              {item.passed ? 'passed' : 'did not pass'}
            </li>
          ))}
        </ul>
      ) : (
        <p className="ev-quiet">
          {outcome === 'passed'
            ? 'Passed the recorded checks. Individual check results were not recorded.'
            : 'Individual check results were not recorded.'}
        </p>
      )}
      {measurement?.output_limited && (
        <p>The reply reached the output limit.</p>
      )}
      <h4>Question and answer</h4>
      {kept ? (
        <KeptCaseText
          caseId={row.caseId}
          repeat={column.repeat}
          kept={kept}
          onDelete={onDeleteKept}
          onRetry={onRetryKept}
        />
      ) : text ? (
        <dl className="ev-heat-evidence">
          <dt>Question</dt>
          <dd>{text.question ?? 'Question text not in this report'}</dd>
          <dt>Answer</dt>
          <dd>{text.answer ?? 'Answer text not in this report'}</dd>
        </dl>
      ) : (
        <p className="ev-quiet">
          {origin === 'lab'
            ? 'Text not stored for privacy'
            : 'Question and answer text are not in this report.'}
        </p>
      )}
    </dialog>
  )
}

type Selection = { row: number; column: number }
type Filter = 'all' | 'errors' | HeatmapOutcome

function matching(outcome: HeatmapOutcome, filter: Filter) {
  if (filter === 'all') return true
  if (filter === 'errors') return isHeatmapError(outcome)
  return outcome === filter
}

function linkedCell(
  rows: HeatmapRow[],
  columns: HeatmapColumn[],
): Selection | null {
  const target = caseForHash(window.location.hash)
  const row = target
    ? rows.findIndex((item) => item.caseId === target.caseId)
    : -1
  if (!target || row < 0) return null
  const fits = (c: number) =>
    target.repeat === null || columns[c].repeat === target.repeat
  const cells = rows[row].cells
  const failed = cells.findIndex(
    (cell, c) => fits(c) && cell.outcome !== 'passed',
  )
  const column = failed >= 0 ? failed : cells.findIndex((_, c) => fits(c))
  return column >= 0 ? { row, column } : null
}

export function FailureHeatmap({
  report,
  origin,
  keptTextRunId = '',
}: {
  report: ExperimentReport
  origin: ReportOrigin | null
  // The Lab run whose owner kept its question and answer text; empty when none was kept.
  keptTextRunId?: string
}) {
  const kept = useKeptText(keptTextRunId)
  const deleteKept = () => {
    void deleteKeptText(keptTextRunId)
      .then(() => kept.setKept({ state: 'deleted' }))
      .catch(() => kept.setKept({ state: 'error' }))
  }
  const title = useId()
  const instructions = useId()
  const categoryId = useId()
  const outcomeId = useId()
  const table = useRef<HTMLTableElement>(null)
  const { columns, rows, inconclusive } = useMemo(
    () => caseHeatmap(report),
    [report],
  )
  const [category, setCategory] = useState('')
  const [filter, setFilter] = useState<Filter>('all')
  // A link from Improve names one case and repeat, so that cell opens first.
  const [linked] = useState(() => linkedCell(rows, columns))
  const [focus, setFocus] = useState<Selection | null>(linked)
  const [selection, setSelection] = useState<Selection | null>(linked)
  const categories = [...new Set(rows.map((row) => row.category))]
  const categoryRows = category
    ? rows.filter((row) => row.category === category)
    : rows
  const visible = categoryRows.filter((row) =>
    row.cells.some((cell) => matching(cell.outcome, filter)),
  )
  const focusRow = focus?.row ?? 0
  const tabbable =
    focus?.column ??
    visible[0]?.cells.findIndex((cell) => matching(cell.outcome, filter))
  const singleConfig =
    new Set(columns.map((column) => column.config.id)).size === 1
  const nextStep = heatmapNextStep(heatmapRollup(columns, categoryRows))
  // A link from Improve opened this cell: bring it into view once.
  useEffect(() => {
    if (linked) table.current?.scrollIntoView({ block: 'center' })
  }, [linked])

  function navigate(
    event: KeyboardEvent<HTMLButtonElement>,
    row: number,
    column: number,
  ) {
    const vertical =
      event.key === 'ArrowUp' ? -1 : event.key === 'ArrowDown' ? 1 : 0
    const horizontal =
      event.key === 'ArrowLeft' ? -1 : event.key === 'ArrowRight' ? 1 : 0
    if (!vertical && !horizontal) return
    event.preventDefault()
    let r = row + vertical
    let c = column + horizontal
    while (r >= 0 && r < visible.length && c >= 0 && c < columns.length) {
      if (matching(visible[r].cells[c].outcome, filter)) {
        table.current
          ?.querySelector<HTMLButtonElement>(`[data-heat-cell="${r}:${c}"]`)
          ?.focus()
        return
      }
      r += vertical
      c += horizontal
    }
  }

  return (
    <section className="ev-heatmap" aria-labelledby={title}>
      <h3 id={title}>Failure heatmap</h3>
      {rows.length === 0 ? (
        <p className="ev-quiet">
          This report has no case-level outcomes. Use the scorecard to review
          the recorded totals.
        </p>
      ) : (
        <>
          <p id={instructions}>
            Each row is a case named in the report; each column is{' '}
            {singleConfig ? 'a repeat' : 'a setup and repeat'}. Find issues that
            recur, then open a cell for its evidence. Use arrow keys to move
            between cells and Enter to open details.
          </p>
          <p className="ev-heat-next">
            <strong>What to do next:</strong> {nextStep}
          </p>
          {inconclusive.length > 0 && (
            <p className="ev-heat-inconclusive">
              <strong>Inconclusive:</strong> Too many errors to interpret the{' '}
              {inconclusive.length === 1 ? 'result for' : 'results for'}{' '}
              {inconclusive.join(', ')}.
            </p>
          )}
          <div className="ev-heat-filters">
            <label>
              <span id={categoryId}>Category</span>
              <select
                aria-labelledby={categoryId}
                value={category}
                onChange={(event) => {
                  setCategory(event.target.value)
                  setFocus(null)
                }}
              >
                <option value="">All categories</option>
                {categories.map((name) => (
                  <option key={name} value={name}>
                    {categoryLabel(name)}
                  </option>
                ))}
              </select>
            </label>
            <label>
              <span id={outcomeId}>Outcome</span>
              <select
                aria-labelledby={outcomeId}
                value={filter}
                onChange={(event) => {
                  const next = event.target.value
                  if (next === 'all' || next === 'errors') setFilter(next)
                  else {
                    const outcome = outcomes.find((value) => value === next)
                    if (outcome) setFilter(outcome)
                  }
                  setFocus(null)
                }}
              >
                <option value="all">All outcomes</option>
                <option value="errors">All request errors</option>
                {outcomes.map((outcome) => (
                  <option key={outcome} value={outcome}>
                    {labels[outcome]}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <ul className="ev-heat-legend" aria-label="Outcome key">
            {outcomes.map((outcome) => (
              <li key={outcome}>
                <Mark outcome={outcome} /> {labels[outcome]}
              </li>
            ))}
          </ul>
          {visible.length === 0 ? (
            <p role="status">No cases match these filters.</p>
          ) : (
            <div className="ev-heat-scroll">
              <table
                ref={table}
                aria-label="Case outcomes"
                aria-describedby={instructions}
              >
                <thead>
                  <tr>
                    <th scope="col">Case / category</th>
                    {columns.map((column) => (
                      <th key={column.key} scope="col">
                        {!singleConfig && <span>{column.config.label}</span>}
                        {repeatLabel(column.repeat)}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {visible.map((row, r) => (
                    <tr key={row.key}>
                      <th scope="row">
                        <code>{row.caseId}</code>
                        <span>{categoryLabel(row.category)}</span>
                      </th>
                      {row.cells.map((cell, c) => (
                        <td key={columns[c].key}>
                          {matching(cell.outcome, filter) ? (
                            <button
                              type="button"
                              data-heat-cell={`${r}:${c}`}
                              className={`ev-heat-cell ev-heat-${cell.outcome}`}
                              aria-haspopup="dialog"
                              aria-label={`${row.caseId}, ${categoryLabel(row.category)}, ${columnLabel(columns[c])}: ${labels[cell.outcome]}`}
                              tabIndex={
                                r === focusRow && c === tabbable ? 0 : -1
                              }
                              onFocus={() => setFocus({ row: r, column: c })}
                              onKeyDown={(event) => navigate(event, r, c)}
                              onClick={() =>
                                setSelection({ row: r, column: c })
                              }
                            >
                              <Mark outcome={cell.outcome} />
                            </button>
                          ) : (
                            <span aria-label="Filtered out">—</span>
                          )}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <h4>Category rollups</h4>
          <p className="ev-quiet">
            Counts include all outcomes in the selected categories. Scored
            counts follow the scorecard: request errors are excluded, and Quick
            Check also excludes unanswered and blocked attempts.
          </p>
          <ul className="ev-heat-rollups">
            {(category ? [category] : categories).map((name) => {
              const { counts, scored } = heatmapRollup(
                columns,
                categoryRows.filter((row) => row.category === name),
              )
              return (
                <li key={name}>
                  <strong>
                    {categoryLabel(name)} · {scored} scored
                  </strong>
                  <ul className="ev-heat-legend">
                    {outcomes
                      .filter((outcome) => counts[outcome])
                      .map((outcome) => (
                        <li key={outcome}>
                          <Mark outcome={outcome} /> {labels[outcome]}:{' '}
                          {counts[outcome]}
                        </li>
                      ))}
                  </ul>
                </li>
              )
            })}
          </ul>
        </>
      )}
      {selection && (
        <CaseDrawer
          row={visible[selection.row]}
          cell={visible[selection.row].cells[selection.column]}
          column={columns[selection.column]}
          report={report}
          origin={origin}
          kept={keptTextRunId ? kept.kept : null}
          onDeleteKept={deleteKept}
          onRetryKept={kept.retry}
          onClose={() => setSelection(null)}
        />
      )}
    </section>
  )
}
