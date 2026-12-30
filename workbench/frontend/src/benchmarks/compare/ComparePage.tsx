import {
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type RefObject,
} from 'react'
import { CircleCheck, CircleHelp, Equal, TriangleAlert } from 'lucide-react'
import { creationRequest } from '../../agent-creation-client'
import {
  categoryTitles,
  dateLabel,
  dollars,
  evidenceWords,
  outcomeLabels,
  percent,
  seconds,
  verdictLabels,
  type ExperimentReport,
  type Verdict,
} from '../../experiments'
import { experimentProblem } from '../../experiments-client'
import { viewHashes } from '../../navigation'
import { DeltaPill } from '../../evaluate-report/charts'
import { ExportControls } from '../../evaluate-report/ExportMenu'
import {
  CaseDrawer,
  FailureHeatmap,
  Mark,
} from '../../evaluate-report/FailureHeatmap'
import {
  originLabels,
  type HeatmapOutcome,
  type ReportOrigin,
} from '../../evaluate-report/report-model'
import type { BenchmarkEvidence } from '../benchmark-evidence'
import {
  MAX_RUNS,
  MIN_RUNS,
  baselineKey,
  caseFlips,
  compareNextStep,
  deltaRows,
  latestTrackedRun,
  parseCompareResponse,
  parseCompareRuns,
  noTestSetNames,
  pairedSentence,
  setupMetrics,
  testSetGroups,
  testSetName,
  testSetNamesFrom,
  verdictMeaning,
  type CompareResponse,
  type CompareRun,
  type DeltaRow,
  type SetupMetrics,
  type TestSetNames,
} from './compare-model'
import {
  buildComparisonExport,
  comparisonFileName,
  comparisonToHtml,
  comparisonToHtmlArticle,
  comparisonToJson,
  comparisonToMarkdown,
} from './comparison-export'
import { listSuites } from '../suites'
import { TradeOffChart } from './TradeOffChart'
import {
  qualityDeltaText,
  qualityValue,
  type QualityDelta,
} from '../../quality-scores'
import './compare.css'

const heatLabels: Record<HeatmapOutcome, string> = {
  ...outcomeLabels,
  not_checked: 'Not checked / not recorded',
}
const verdictIcons: Record<Verdict, typeof CircleCheck> = {
  ok: Equal,
  improvement: CircleCheck,
  regression: TriangleAlert,
  inconclusive: CircleHelp,
}

type Query = { ids: string[]; baseline: string }

function useCompareRuns() {
  const [runs, setRuns] = useState<CompareRun[] | null>(null)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    const abort = new AbortController()
    void creationRequest('comparisons/runs', {}, abort.signal)
      .then((value) => {
        if (!abort.signal.aborted) setRuns(parseCompareRuns(value))
      })
      .catch((problem) => {
        if (!abort.signal.aborted)
          setError(experimentProblem(problem, 'The saved runs did not load.'))
      })
    return () => abort.abort()
  }, [attempt])
  return {
    runs,
    error,
    retry: () => {
      setError('')
      setRuns(null)
      setAttempt((value) => value + 1)
    },
  }
}

function useComparison(query: Query | null) {
  const [found, setFound] = useState<{
    key: string
    value: CompareResponse
  } | null>(null)
  const [error, setError] = useState<{ key: string; text: string } | null>(null)
  const [attempt, setAttempt] = useState(0)
  const key = query ? `${query.ids.join(',')}|${query.baseline}` : ''
  useEffect(() => {
    if (!query) return
    const abort = new AbortController()
    const params = new URLSearchParams({
      ids: query.ids.join(','),
      baseline: query.baseline,
    })
    void creationRequest(`comparisons?${params}`, {}, abort.signal)
      .then((value) => {
        if (abort.signal.aborted) return
        setFound({ key, value: parseCompareResponse(value) })
      })
      .catch((problem) => {
        if (!abort.signal.aborted)
          setError({
            key,
            text: experimentProblem(problem, 'The comparison did not load.'),
          })
      })
    return () => abort.abort()
  }, [query, key, attempt])
  return {
    value: found?.key === key ? found.value : null,
    error: error?.key === key ? error.text : '',
    retry: () => {
      setError(null)
      setAttempt((value) => value + 1)
    },
  }
}

// Saved suite names and template labels for the group headings. Either list failing just leaves shorter ids.
function useTestSetNames() {
  const [names, setNames] = useState<TestSetNames>(noTestSetNames)
  useEffect(() => {
    const abort = new AbortController()
    const quiet = (request: Promise<unknown>) =>
      request.catch(() => null as unknown)
    void Promise.all([
      quiet(listSuites(abort.signal)),
      quiet(creationRequest('agent-templates', {}, abort.signal)),
    ]).then(([suites, catalog]) => {
      if (!abort.signal.aborted) setNames(testSetNamesFrom(suites, catalog))
    })
    return () => abort.abort()
  }, [])
  return names
}

const runWhen = (run: CompareRun) =>
  run.createdAt ? dateLabel(run.createdAt) : 'Date not recorded'

function runDetail(run: CompareRun) {
  return [
    run.origin ? originLabels[run.origin] : null,
    run.model,
    `${run.caseCount} ${run.caseCount === 1 ? 'case' : 'cases'}${run.repeats ? ` × ${run.repeats} ${run.repeats === 1 ? 'repeat' : 'repeats'}` : ''}`,
    run.passRate === null ? null : `${percent(run.passRate)} passed`,
  ]
    .filter(Boolean)
    .join(' · ')
}

function Picker({
  runs,
  picked,
  baseline,
  onToggle,
  onBaseline,
  onCompare,
  names,
}: {
  runs: CompareRun[]
  picked: string[]
  baseline: string
  onToggle: (id: string) => void
  onBaseline: (id: string) => void
  onCompare: () => void
  names: TestSetNames
}) {
  const baselineId = useId()
  const hintId = useId()
  const groups = testSetGroups(runs)
  const unavailable = runs.filter((run) => run.unavailable)
  const byId = new Map(runs.map((run) => [run.id, run]))
  const full = picked.length >= MAX_RUNS
  const ready = picked.length >= MIN_RUNS
  return (
    <section className="cmp-picker" aria-labelledby="cmp-picker-title">
      <h2 id="cmp-picker-title">Pick runs to compare</h2>
      <p id={hintId}>
        Pick {MIN_RUNS} to {MAX_RUNS} saved runs. Runs are grouped by test set:
        only runs that asked the same questions, with the same fingerprint, can
        be judged against each other.
      </p>
      {groups.length === 0 ? (
        <div className="benchmark-empty">
          <h3>No runs can be compared yet</h3>
          <p>
            Compare needs at least two Benchmark runs of the same saved suite
            version or the Standard checks. Quick Checks and typed questions
            can&rsquo;t be matched. Run a Benchmark for each version or setup,
            then come back.
          </p>
          <a className="benchmark-action" href={viewHashes.configure}>
            Set up a Benchmark
          </a>
        </div>
      ) : (
        groups.map((group) => (
          <fieldset key={group.key} className="cmp-group">
            <legend>
              {testSetName(group.datasetId, names)}
              <span>
                {' · '}
                {group.runs.length} {group.runs.length === 1 ? 'run' : 'runs'} ·
                fingerprint <code>{group.fingerprint.slice(0, 12)}</code>
              </span>
            </legend>
            {group.runs.length < MIN_RUNS && (
              <p className="cmp-quiet">
                Only one run of this test set. Run this suite again as a
                Benchmark to compare.
              </p>
            )}
            <ul>
              {group.runs.map((run) => {
                const checked = picked.includes(run.id)
                return (
                  <li key={run.id}>
                    <label className="cmp-run">
                      <input
                        type="checkbox"
                        checked={checked}
                        disabled={!checked && full}
                        onChange={() => onToggle(run.id)}
                      />
                      <span className="visually-hidden">Pick </span>
                      <span>
                        <strong>{run.label}</strong>
                        <small>
                          {runWhen(run)} · {runDetail(run)}
                        </small>
                      </span>
                    </label>
                  </li>
                )
              })}
            </ul>
          </fieldset>
        ))
      )}
      {unavailable.length > 0 && (
        <details className="cmp-unavailable">
          <summary>
            {unavailable.length}{' '}
            {unavailable.length === 1
              ? 'saved run can’t be compared'
              : 'saved runs can’t be compared'}
          </summary>
          <ul>
            {unavailable.map((run) => (
              <li key={run.id}>
                <strong>{run.label}</strong> · {runWhen(run)}
                <p>{run.unavailable}</p>
              </li>
            ))}
          </ul>
        </details>
      )}
      {groups.length > 0 && (
        <div className="cmp-actions">
          <label htmlFor={baselineId} className="benchmark-field">
            Baseline
            <select
              id={baselineId}
              value={baseline}
              disabled={!picked.length}
              onChange={(event) => onBaseline(event.target.value)}
            >
              {!picked.length && <option value="">Pick runs first</option>}
              {picked.map((id) => (
                <option key={id} value={id}>
                  {byId.get(id)?.label ?? id} ·{' '}
                  {byId.get(id) ? runWhen(byId.get(id)!) : ''}
                </option>
              ))}
            </select>
          </label>
          <button
            type="button"
            className="ev-button ev-button-primary"
            disabled={!ready}
            onClick={onCompare}
          >
            {ready
              ? `Compare ${picked.length} runs`
              : `Pick ${MIN_RUNS - picked.length} more`}
          </button>
          <p className="cmp-quiet" aria-live="polite">
            {picked.length} of {MAX_RUNS} picked
            {full ? '. Remove one to pick another.' : ''}
          </p>
        </div>
      )}
    </section>
  )
}

type HeadingRef = RefObject<HTMLHeadingElement | null>

function Mismatch({
  reasons,
  headingRef,
}: {
  reasons: string[]
  headingRef?: HeadingRef
}) {
  return (
    <section
      className="cmp-mismatch"
      role="alert"
      aria-labelledby="cmp-mismatch-title"
    >
      <h2 id="cmp-mismatch-title" ref={headingRef} tabIndex={-1}>
        <TriangleAlert size={18} aria-hidden="true" /> These runs can’t be
        compared
      </h2>
      <ul>
        {reasons.map((reason) => (
          <li key={reason}>{reason}</li>
        ))}
      </ul>
      <p>
        No verdict is shown: numbers from different questions or checks would
        look comparable when they aren’t. Pick runs from one test set group
        above.
      </p>
    </section>
  )
}

function interval(row: SetupMetrics) {
  return row.interval
    ? `95% interval ${percent(row.interval.low)}–${percent(row.interval.high)}`
    : 'Interval not available'
}

function SetupTable({ rows }: { rows: SetupMetrics[] }) {
  return (
    <div className="cmp-scroll">
      <table className="cmp-table" aria-labelledby="cmp-setups-title">
        <thead>
          <tr>
            <th scope="col">Run</th>
            <th scope="col">Pass rate</th>
            <th scope="col">Reply time p50 / p95</th>
            <th scope="col">Est. cost / 100 conversations</th>
            <th scope="col">Est. cost / passed task</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.id}>
              <th scope="row">
                {row.label}
                <small>
                  {row.baseline ? 'Baseline · ' : ''}
                  {row.model}
                </small>
              </th>
              <td>
                {percent(row.passRate)}
                <small>
                  {row.safetySummary
                    ? `${row.safetySummary} · `
                    : row.passes !== null
                      ? `${row.passes} of ${row.scored} scored · `
                      : ''}
                  {interval(row)}
                </small>
                {row.errored > 0 && (
                  <small>
                    {row.errored} request{' '}
                    {row.errored === 1 ? 'error' : 'errors'} left out
                    {row.inconclusive ? ' · inconclusive' : ''}
                  </small>
                )}
              </td>
              <td>
                {seconds(row.p50)} / {seconds(row.p95)}
              </td>
              <td>{dollars(row.costPer100)}</td>
              <td>
                {row.costPerSuccess !== null
                  ? dollars(
                      row.costPerSuccess,
                      row.costPerSuccess < 0.001 ? 6 : 4,
                    )
                  : row.noPasses
                    ? 'No passed tasks'
                    : 'Not measured'}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function VerdictBadge({ verdict, label }: { verdict: Verdict; label: string }) {
  const Icon = verdictIcons[verdict]
  return (
    <span className={`cmp-verdict cmp-verdict-${verdict}`}>
      <Icon size={15} aria-hidden="true" />
      {label}
    </span>
  )
}

function DeltaTable({
  rows,
  baselineLabel,
}: {
  rows: DeltaRow[]
  baselineLabel: string
}) {
  const context = `compared with ${baselineLabel}`
  const change = (row: DeltaRow, pill: DeltaRow['passRate']) =>
    pill ? (
      <DeltaPill
        {...pill}
        tone={row.verdict === 'inconclusive' ? 'neutral' : pill.tone}
        srContext={context}
      />
    ) : (
      <span className="cmp-quiet">Not measured</span>
    )
  return (
    <ul className="cmp-deltas">
      {rows.map((row) => (
        <li key={row.id}>
          <div className="cmp-delta-head">
            <h3>{row.label}</h3>
            <VerdictBadge verdict={row.verdict} label={row.verdictLabel} />
          </div>
          <p className="cmp-quiet">{verdictMeaning[row.verdict]}</p>
          <dl>
            <div>
              <dt>Pass rate</dt>
              <dd>{change(row, row.passRate)}</dd>
            </div>
            <div>
              <dt>Reply time p50</dt>
              <dd>{change(row, row.latency)}</dd>
            </div>
            <div>
              <dt>Est. cost</dt>
              <dd>{change(row, row.cost)}</dd>
            </div>
          </dl>
          <p className="cmp-paired">{pairedSentence(row.paired)}</p>
          {row.comparison && row.comparison.reasons.length > 0 && (
            <details>
              <summary>Why this verdict</summary>
              <ul className="ev-reasons">
                {row.comparison.reasons.map((reason) => (
                  <li key={reason}>{reason}</li>
                ))}
              </ul>
            </details>
          )}
        </li>
      ))}
    </ul>
  )
}

function Flips({
  report,
  origin,
  candidates,
}: {
  report: ExperimentReport
  origin: ReportOrigin
  candidates: DeltaRow[]
}) {
  const pickId = useId()
  const [candidate, setCandidate] = useState(candidates[0]?.id ?? '')
  const [open, setOpen] = useState<{ row: number; column: number } | null>(null)
  const chosen = candidates.some((row) => row.id === candidate)
    ? candidate
    : (candidates[0]?.id ?? '')
  const { columns, flips, unclear, mixed } = useMemo(
    () => caseFlips(report, report.baseline_config_id, chosen),
    [report, chosen],
  )
  const regressed = flips.filter((flip) => flip.kind === 'regressed')
  const fixed = flips.filter((flip) => flip.kind === 'fixed')
  const baseline = report.configs.find(
    (config) => config.id === report.baseline_config_id,
  )
  const list = (title: string, items: typeof flips, offset: number) => (
    <div className="cmp-flip-list">
      <h4>
        {title} · {items.length}
      </h4>
      {items.length === 0 ? (
        <p className="cmp-quiet">None.</p>
      ) : (
        <ul>
          {items.map((flip, index) => (
            <li key={flip.row.key}>
              <span className="cmp-flip-case">
                <code>{flip.row.caseId}</code>
                <small>
                  {categoryTitles[flip.row.category] ?? flip.row.category}
                </small>
              </span>
              {(
                [
                  ['Baseline', flip.baselineColumn],
                  ['Compared run', flip.candidateColumn],
                ] as const
              ).map(([side, column]) => {
                const outcome = flip.row.cells[column].outcome
                return (
                  <button
                    key={side}
                    type="button"
                    className="ev-button cmp-flip-cell"
                    aria-haspopup="dialog"
                    aria-label={`${flip.row.caseId}, ${side.toLowerCase()}: ${heatLabels[outcome]}. Open case details`}
                    onClick={() => setOpen({ row: offset + index, column })}
                  >
                    <Mark outcome={outcome} /> {side}
                  </button>
                )
              })}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
  const ordered = [...regressed, ...fixed]
  const selected = open && ordered[open.row]
  return (
    <section className="cmp-section" aria-labelledby="cmp-flips-title">
      <h2 id="cmp-flips-title">Cases that changed</h2>
      <p>
        A case flips when it passed every scored attempt on one side and none on
        the other. Open either side for the case’s evidence.
      </p>
      {candidates.length > 1 && (
        <label htmlFor={pickId} className="benchmark-field cmp-inline-field">
          Compare {baseline?.label ?? 'the baseline'} with
          <select
            id={pickId}
            value={chosen}
            onChange={(event) => {
              setCandidate(event.target.value)
              setOpen(null)
            }}
          >
            {candidates.map((row) => (
              <option key={row.id} value={row.id}>
                {row.label}
              </option>
            ))}
          </select>
        </label>
      )}
      <div className="cmp-flips">
        {list('Passed → did not pass', regressed, 0)}
        {list('Did not pass → passed', fixed, regressed.length)}
      </div>
      {(unclear > 0 || mixed > 0) && (
        <p className="cmp-quiet">
          {unclear > 0 &&
            `${unclear} ${unclear === 1 ? 'case has' : 'cases have'} only request errors or unrecorded outcomes on one side, so ${unclear === 1 ? 'it' : 'they'} can’t flip. `}
          {mixed > 0 &&
            `${mixed} ${mixed === 1 ? 'case' : 'cases'} passed only some repeats on one side; see the heatmap below.`}
        </p>
      )}
      {selected && open && (
        <CaseDrawer
          row={selected.row}
          cell={selected.row.cells[open.column]}
          column={columns[open.column]}
          report={report}
          origin={origin}
          kept={null}
          onDeleteKept={() => {}}
          onRetryKept={() => {}}
          onClose={() => setOpen(null)}
        />
      )}
    </section>
  )
}

function QualityDeltas({
  quality,
  report,
  baselineLabel,
}: {
  quality: Record<string, QualityDelta[]>
  report: ExperimentReport
  baselineLabel: string
}) {
  const labelOf = (id: string) =>
    report.configs.find((config) => config.id === id)?.label ?? id
  const missing = <span className="cmp-quiet">No score</span>
  return (
    <section className="cmp-section" aria-labelledby="cmp-quality-title">
      <h2 id="cmp-quality-title">Quality scores against the baseline</h2>
      <p>
        Means from Foundry&rsquo;s built-in evaluators. They are advisory and
        never change a verdict. A change is shown only when both runs were
        scored on the same scale by the same judge deployment.
      </p>
      {Object.entries(quality).map(([runId, rows], index) => {
        const titleId = `cmp-quality-run-${index}`
        return (
          <div key={runId} className="cmp-quality-run">
            <h3 id={titleId}>{labelOf(runId)}</h3>
            <div className="cmp-scroll">
              <table className="cmp-table" aria-labelledby={titleId}>
                <thead>
                  <tr>
                    <th scope="col">Evaluator</th>
                    <th scope="col">{baselineLabel} (baseline)</th>
                    <th scope="col">This run</th>
                    <th scope="col">Change</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((row) => (
                    <tr key={row.key}>
                      <th scope="row">{row.label}</th>
                      <td>
                        {qualityValue(row.scale, row.baseline) ?? missing}
                      </td>
                      <td>{qualityValue(row.scale, row.mean) ?? missing}</td>
                      <td>
                        {row.delta !== null ? (
                          qualityDeltaText(row.scale, row.delta)
                        ) : (
                          <span className="cmp-quiet">
                            {row.reason || 'No change to show'}
                          </span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )
      })}
    </section>
  )
}

function Results({
  response,
  names,
  headingRef,
}: {
  response: Extract<CompareResponse, { status: 'matched' }>
  names: TestSetNames
  headingRef: HeadingRef
}) {
  const { report, paired, quality } = response
  const origin = report.origin ?? 'lab'
  const metrics = setupMetrics(report)
  const deltas = deltaRows(report, paired)
  const baseline = metrics.find((row) => row.baseline)
  const baselineLabel = baseline?.label ?? 'the baseline'
  return (
    <div className="cmp-results">
      <section className="cmp-summary" aria-labelledby="cmp-summary-title">
        <h2 id="cmp-summary-title" ref={headingRef} tabIndex={-1}>
          What this comparison says
        </h2>
        <p>
          {metrics.length} runs of the test set{' '}
          <strong>{testSetName(report.dataset.id, names)}</strong>, each judged
          against the baseline, {baselineLabel}, with the same verdict rules as
          Analyze.{' '}
          {report.evidence_class
            ? `${evidenceWords[report.evidence_class]}.`
            : ''}
        </p>
        <p className="cmp-next">
          <strong>What to do next:</strong>{' '}
          {compareNextStep(deltas, baselineLabel)}
        </p>
      </section>
      <section className="cmp-section" aria-labelledby="cmp-setups-title">
        <h2 id="cmp-setups-title">Results by run</h2>
        <p>
          Pass rates leave out request errors, as on the scorecard. Costs are
          estimates at list prices; cost per passed task is the cost of the
          answered conversations divided by the ones that passed.
        </p>
        <SetupTable rows={metrics} />
      </section>
      <section className="cmp-section" aria-labelledby="cmp-deltas-title">
        <h2 id="cmp-deltas-title">Changes against the baseline</h2>
        <p>
          Each verdict comes from the Lab’s verdict rules. “Within limits” means
          no regression was found; the rules never name a winner.
        </p>
        <DeltaTable rows={deltas} baselineLabel={baselineLabel} />
      </section>
      {Object.keys(quality).length > 0 && (
        <QualityDeltas
          quality={quality}
          report={report}
          baselineLabel={baselineLabel}
        />
      )}
      <section className="cmp-section" aria-labelledby="cmp-tradeoff-title">
        <h2 id="cmp-tradeoff-title">Quality, speed and cost</h2>
        <TradeOffChart rows={metrics} />
      </section>
      <Flips report={report} origin={origin} candidates={deltas} />
      <FailureHeatmap report={report} origin={origin} />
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

export type CompareSelection = {
  picked: string[]
  baseline: string
  query: Query | null
}

const trackedBaselinesKey = 'ai-foundry-lab-tracked-baselines'

function TrackedRun({
  baseline,
  candidate,
}: {
  baseline: CompareRun
  candidate?: CompareRun
}) {
  const query = useMemo(
    () =>
      candidate
        ? { ids: [baseline.id, candidate.id], baseline: baseline.id }
        : null,
    [baseline.id, candidate],
  )
  const check = useComparison(query)
  const found = check.value
  const delta =
    found?.status === 'matched'
      ? deltaRows(found.report, found.paired)[0]
      : null
  const verdict =
    delta?.verdict === 'ok'
      ? (delta.paired?.trackingVerdict ?? delta.verdict)
      : delta?.verdict
  if (!candidate) return <p>No later saved run for this agent and test set.</p>
  return (
    <>
      <p role="status">
        {candidate.label} · {runWhen(candidate)}:{' '}
        {check.error
          ? 'Check unavailable'
          : !found
            ? 'Checking…'
            : verdict
              ? verdictLabels[verdict]
              : 'Not comparable'}
      </p>
      {check.error && (
        <p role="alert">
          {check.error}{' '}
          <button type="button" className="ev-button" onClick={check.retry}>
            Try again
          </button>
        </p>
      )}
      {found?.status === 'mismatch' && <Mismatch reasons={found.reasons} />}
      {delta?.comparison && (
        <details>
          <summary>Why this verdict?</summary>
          <ul>
            {delta.comparison.reasons.map((reason) => (
              <li key={reason}>{reason}</li>
            ))}
          </ul>
        </details>
      )}
    </>
  )
}

function TrackedBaselines({
  runs,
  selected,
  names,
}: {
  runs: CompareRun[]
  selected: CompareRun | undefined
  names: TestSetNames
}) {
  const [stored, setStored] = useState(() => {
    try {
      const saved: unknown = JSON.parse(
        localStorage.getItem(trackedBaselinesKey) ?? '[]',
      )
      return {
        ids: Array.isArray(saved)
          ? saved.filter((id): id is string => typeof id === 'string')
          : [],
        error: '',
      }
    } catch {
      return {
        ids: [],
        error: 'Saved baseline pins could not be read in this browser.',
      }
    }
  })
  const byId = new Map(runs.map((run) => [run.id, run]))
  const pin =
    selected && selected.agent && selected.fingerprint && !selected.unavailable
      ? selected
      : null
  function save(ids: string[]) {
    try {
      localStorage.setItem(trackedBaselinesKey, JSON.stringify(ids))
      setStored({ ids, error: '' })
    } catch {
      setStored((before) => ({
        ...before,
        error: 'Baseline pins could not be saved in this browser.',
      }))
    }
  }
  return (
    <section className="cmp-picker" aria-labelledby="cmp-tracking-title">
      <h2 id="cmp-tracking-title">Track regressions</h2>
      <p>
        {testSetGroups(runs).length > 0
          ? 'Pick a run below to pin it as a baseline in this browser.'
          : 'Once you have a Benchmark run, you can pin it here as a baseline in this browser.'}{' '}
        When you open Compare, the Lab checks the newest later run for the same
        agent and test set. No new runs start.
      </p>
      {pin && (
        <button
          type="button"
          className="ev-button"
          disabled={stored.ids.includes(pin.id)}
          onClick={() =>
            save([
              ...stored.ids.filter((id) => {
                const existing = byId.get(id)
                return !existing || baselineKey(existing) !== baselineKey(pin)
              }),
              pin.id,
            ])
          }
        >
          {stored.ids.includes(pin.id)
            ? 'Baseline pinned'
            : `Pin ${pin.label} as baseline`}
        </button>
      )}
      {stored.error && <p role="alert">{stored.error}</p>}
      {stored.ids.map((id) => {
        const baseline = byId.get(id)
        const label = baseline?.label ?? id
        return (
          <div className="cmp-group" key={id}>
            <h3>{label}</h3>
            {baseline ? (
              <>
                <p>
                  {testSetName(baseline.datasetId, names)} · {runWhen(baseline)}{' '}
                  · fingerprint <code>{baseline.fingerprint}</code>
                </p>
                {baseline.unavailable ? (
                  <p role="status">{baseline.unavailable}</p>
                ) : (
                  <TrackedRun
                    baseline={baseline}
                    candidate={latestTrackedRun(baseline, runs)}
                  />
                )}
              </>
            ) : (
              <p>The pinned run is no longer available.</p>
            )}
            <button
              type="button"
              className="ev-button"
              aria-label={`Unpin ${label}`}
              onClick={() => save(stored.ids.filter((item) => item !== id))}
            >
              Unpin baseline
            </button>
          </div>
        )
      })}
    </section>
  )
}

export function ComparePage({
  onEvidence,
  saved,
  onSave,
}: {
  onEvidence?: (evidence: BenchmarkEvidence | null) => void
  // The picks and the last comparison, kept by the workspace so presenter view can return to them.
  saved?: CompareSelection | null
  onSave?: (selection: CompareSelection) => void
}) {
  const list = useCompareRuns()
  const names = useTestSetNames()
  const [picked, setPicked] = useState<string[]>(saved?.picked ?? [])
  const [baseline, setBaseline] = useState(saved?.baseline ?? '')
  const [query, setQuery] = useState<Query | null>(saved?.query ?? null)
  useEffect(() => {
    onSave?.({ picked, baseline, query })
  }, [picked, baseline, query, onSave])
  const comparison = useComparison(query)
  const resultHeading = useRef<HTMLHeadingElement>(null)
  // Set when someone selects Compare, so a restored comparison or a baseline change never takes the focus.
  const showResult = useRef(false)
  const { value: result, error: failure } = comparison
  useEffect(() => {
    if (!showResult.current || !query || !result || failure) return
    showResult.current = false
    const heading = resultHeading.current
    const pane = heading?.closest('main')
    if (!heading || !pane) return
    heading.focus({ preventScroll: true })
    // scrollIntoView would also move the page behind the app and hide its header.
    pane.scrollTo({
      top:
        pane.scrollTop +
        heading.getBoundingClientRect().top -
        pane.getBoundingClientRect().top,
      behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches
        ? 'auto'
        : 'smooth',
    })
  }, [query, result, failure])
  const runs = list.runs
  const chosenBaseline = picked.includes(baseline)
    ? baseline
    : ([...picked].sort((a, b) => {
        const when = (id: string) =>
          runs?.find((run) => run.id === id)?.createdAt ?? ''
        return when(a).localeCompare(when(b))
      })[0] ?? '')
  const matched =
    comparison.value?.status === 'matched' ? comparison.value : null

  useEffect(() => {
    onEvidence?.(
      matched
        ? {
            report: matched.report,
            setupId:
              matched.report.configs.find(
                (config) => config.id !== matched.report.baseline_config_id,
              )?.id ?? '',
            origin: matched.report.origin ?? 'lab',
          }
        : null,
    )
  }, [matched, onEvidence])

  const announcement = !query
    ? ''
    : comparison.error
      ? ''
      : !comparison.value
        ? 'Comparing runs'
        : comparison.value.status === 'mismatch'
          ? 'These runs can’t be compared'
          : 'Comparison ready'

  return (
    <main className="secondary-view benchmark-page cmp-page">
      <div className="benchmark-width">
        <h1>Compare runs of the same test set</h1>
        <p className="benchmark-lede">
          Put saved runs side by side to decide whether to switch. Each run is
          judged against a baseline you choose, with the same rules as Analyze.
          A run can be worse or inconclusive; the Lab never names a winner the
          evidence doesn’t support.
        </p>
        <p role="status" className="visually-hidden">
          {announcement}
        </p>
        {runs && (
          <TrackedBaselines
            runs={runs}
            selected={runs.find((run) => run.id === chosenBaseline)}
            names={names}
          />
        )}
        {list.error ? (
          <div role="alert" className="ev-problem">
            <p>{list.error}</p>
            <button type="button" className="ev-button" onClick={list.retry}>
              Try again
            </button>
          </div>
        ) : !runs ? (
          <div
            className="ev-skeleton"
            aria-busy="true"
            aria-label="Loading saved runs"
          >
            <span className="ev-skeleton-line ev-skeleton-wide" />
            <span className="ev-skeleton-line" />
            <span className="ev-skeleton-line" />
          </div>
        ) : (
          <Picker
            runs={runs}
            picked={picked}
            baseline={chosenBaseline}
            onToggle={(id) =>
              setPicked((list) =>
                list.includes(id)
                  ? list.filter((item) => item !== id)
                  : list.length < MAX_RUNS
                    ? [...list, id]
                    : list,
              )
            }
            onBaseline={(id) => {
              setBaseline(id)
              showResult.current = false
              if (
                query &&
                query.ids.length === picked.length &&
                picked.every((item) => query.ids.includes(item))
              )
                setQuery({ ids: query.ids, baseline: id })
            }}
            onCompare={() => {
              showResult.current = true
              setQuery({ ids: [...picked], baseline: chosenBaseline })
            }}
            names={names}
          />
        )}
        {query &&
          (comparison.error ? (
            <div role="alert" className="ev-problem">
              <p>{comparison.error}</p>
              <button
                type="button"
                className="ev-button"
                onClick={comparison.retry}
              >
                Try again
              </button>
            </div>
          ) : !comparison.value ? (
            <div
              className="ev-skeleton cmp-loading"
              aria-busy="true"
              aria-label="Comparing runs"
            >
              <span className="ev-skeleton-line ev-skeleton-wide" />
              <div className="ev-skeleton-tiles">
                <span className="ev-skeleton-block" />
                <span className="ev-skeleton-block" />
                <span className="ev-skeleton-block" />
              </div>
            </div>
          ) : comparison.value.status === 'mismatch' ? (
            <Mismatch
              reasons={comparison.value.reasons}
              headingRef={resultHeading}
            />
          ) : (
            <Results
              response={comparison.value}
              names={names}
              headingRef={resultHeading}
            />
          ))}
      </div>
    </main>
  )
}
