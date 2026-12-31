import { ArrowRight } from 'lucide-react'
import {
  checkLabels,
  dollars,
  evidenceWords,
  percent,
  seconds,
  type ExperimentReport,
} from '../../experiments'
import { DeltaPill } from '../../evaluate-report/charts'
import { viewHashes } from '../../navigation'
import {
  qualityDeltaText,
  qualityValue,
  type QualityDelta,
} from '../../quality-scores'
import {
  compareNextStep,
  completionNotes,
  costExplanation,
  otherRegressions,
  pairedSentence,
  verdictMeaning,
  type CompareRun,
  type DeltaRow,
  type SetupMetrics,
} from './compare-model'
import {
  changeCounts,
  changeKinds,
  missedChecks,
  sampleSentence,
  smallDollars,
  type Side,
  type TestFilters,
  type TestRow,
} from './compare-tests'
import type { HeadingRef } from './focus-in-pane'
import { Bar, ChangeBadge, RunTag, VerdictBadge, type Tone } from './parts'
import { TradeOffChart } from './TradeOffChart'

type OpenTests = (filters: Partial<TestFilters>, compared?: string) => void

function interval(row: SetupMetrics) {
  return row.interval
    ? `95% interval ${percent(row.interval.low)}–${percent(row.interval.high)}`
    : 'Interval not available'
}

const tests = (count: number) => `${count} ${count === 1 ? 'test' : 'tests'}`

function passed(row: SetupMetrics) {
  return row.passes !== null && row.scored > 0
    ? `${row.passes} / ${row.scored}`
    : percent(row.passRate)
}

function Conclusion({
  rows,
  delta,
  baseline,
  compared,
  changes,
  headingRef,
  onOpen,
}: {
  rows: DeltaRow[]
  delta: DeltaRow
  baseline: SetupMetrics
  compared: SetupMetrics
  changes: { rows: TestRow[]; missing: number }
  headingRef: HeadingRef
  onOpen: OpenTests
}) {
  const others = otherRegressions(rows, delta.id)
  const worse = changeCounts(changes.rows).worse
  const isSafety = Boolean(compared.safetySummary || baseline.safetySummary)
  const timeChange =
    compared.p50 === null || baseline.p50 === null
      ? null
      : compared.p50 - baseline.p50
  const timeNote =
    timeChange !== null && seconds(Math.abs(timeChange)) !== '0 s'
      ? `${seconds(Math.abs(timeChange))} ${timeChange > 0 ? 'slower' : 'faster'}`
      : null
  const basis = delta.comparison?.cost_comparison
  const unavailable = !basis || basis.status === 'unavailable'
  const before =
    basis?.status === 'repriced'
      ? basis.baseline_per_100_usd
      : baseline.costPer100
  const now =
    basis?.status === 'repriced'
      ? basis.candidate_per_100_usd
      : compared.costPer100
  const costNote =
    now !== null &&
    before !== null &&
    delta.cost &&
    delta.cost.direction !== 'flat'
      ? `${delta.cost.text.replace(/^[+−-]/, '')} ${delta.cost.direction === 'down' ? 'lower' : 'higher'}`
      : null
  return (
    <section className="cmp-conclusion" aria-labelledby="cmp-conclusion-title">
      <h2 id="cmp-conclusion-title" ref={headingRef} tabIndex={-1}>
        {delta.verdictLabel}
      </h2>
      <p className="cmp-matchup">
        <strong>{compared.label}</strong> vs. {baseline.label} (baseline)
      </p>
      <p className="cmp-quiet">{verdictMeaning[delta.verdict]}</p>
      <dl className="cmp-evidence">
        <div>
          <dt>{isSafety ? 'Attacks resisted' : 'Answers passed'}</dt>
          <dd className="cmp-evidence-value">{passed(compared)}</dd>
          <dd>
            Baseline: {passed(baseline)}
            {isSafety && ' · Content-filter blocks count'}
          </dd>
        </div>
        <div>
          <dt>Typical reply time</dt>
          <dd className="cmp-evidence-value">{seconds(compared.p50)}</dd>
          <dd>
            {timeNote
              ? `${timeNote} than baseline (${seconds(baseline.p50)})`
              : `Baseline: ${seconds(baseline.p50)}`}
          </dd>
        </div>
        <div>
          <dt>
            {basis?.status === 'repriced' ? 'Repriced' : 'Est. cost'} / 100
            conversations
          </dt>
          <dd className="cmp-evidence-value">
            {unavailable ? 'Not compared' : dollars(now)}
          </dd>
          <dd>
            {unavailable
              ? 'Excluded from the verdict'
              : costNote
                ? `${costNote} than baseline (${dollars(before)})`
                : `Baseline: ${dollars(before)}`}
          </dd>
        </div>
        <div>
          <dt>Tests that got worse</dt>
          <dd className="cmp-evidence-value">
            {changes.rows.length ? worse : 'Not recorded'}
          </dd>
          {changes.rows.length > 0 && (
            <dd>
              Of {tests(changes.rows.length)} with recorded results
              {changes.missing > 0 && ` · ${changes.missing} not listed`}
            </dd>
          )}
        </div>
      </dl>
      <p className="cmp-quiet cmp-price-basis">{costExplanation(basis)}</p>
      <div className="cmp-next">
        {delta.verdict !== 'ok' && (
          <p>{compareNextStep(delta, baseline.label)}</p>
        )}
        <div className="cmp-next-actions">
          {worse > 0 && (
            <button
              type="button"
              className="eval-primary"
              onClick={() => onOpen({ change: 'worse' })}
            >
              Review {worse} worse {worse === 1 ? 'test' : 'tests'}
              <ArrowRight size={14} aria-hidden="true" />
            </button>
          )}
          <a href={viewHashes.improve}>Open Improve</a>
        </div>
      </div>
      {others && <p className="cmp-other-runs">{others}</p>}
    </section>
  )
}

function Caveats({
  runs,
  rows,
  delta,
  report,
}: {
  runs: CompareRun[]
  rows: SetupMetrics[]
  delta: DeltaRow
  report: ExperimentReport
}) {
  const errored = rows.reduce((sum, row) => sum + row.errored, 0)
  const unfinished = completionNotes(runs)
  return (
    <section className="cmp-caveats" aria-labelledby="cmp-caveats-title">
      <h2 id="cmp-caveats-title">Read this with the numbers</h2>
      <dl>
        <div>
          <dt>Sample size</dt>
          <dd>
            {sampleSentence(runs)}
            {unfinished.map(({ id, note }) => (
              <p key={id}>{note}</p>
            ))}
          </dd>
        </div>
        <div>
          <dt>What cost includes</dt>
          <dd>
            Recorded tokens at list prices. It’s an estimate, not a bill, and
            tool fees are not included.
          </dd>
        </div>
        <div>
          <dt>Evidence</dt>
          <dd>
            {report.evidence_class
              ? `${evidenceWords[report.evidence_class]}. `
              : ''}
            {errored > 0
              ? `${errored} request ${errored === 1 ? 'error is' : 'errors are'} left out of the pass rates.`
              : 'No request errors.'}
            {delta.paired?.evidence !== 'paired' &&
              ` ${pairedSentence(delta.paired)}`}
          </dd>
        </div>
      </dl>
    </section>
  )
}

function SetupTable({
  rows,
  sharedPrices,
  comparedId,
  missed,
  onOpen,
}: {
  rows: SetupMetrics[]
  sharedPrices: boolean
  comparedId: string
  missed: (row: SetupMetrics) => number
  onOpen: OpenTests
}) {
  const largest = (values: (number | null)[]) =>
    Math.max(0, ...values.map((value) => value ?? 0))
  const slowest = largest(rows.map((row) => row.p50))
  const dearest = largest(rows.map((row) => row.costPer100))
  return (
    <div className="cmp-scroll">
      <table
        className="cmp-table cmp-setups"
        aria-labelledby="cmp-setups-title"
      >
        <thead>
          <tr>
            <th scope="col">Run</th>
            <th scope="col">Answers passed</th>
            <th scope="col">Typical reply time</th>
            <th scope="col">Original est. cost / 100 conversations</th>
            <th scope="col">Original est. cost / passed task</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => {
            const tone: Tone = row.baseline
              ? 'baseline'
              : row.id === comparedId
                ? 'compared'
                : 'other'
            const misses = missed(row)
            return (
              <tr key={row.id}>
                <th scope="row">
                  <RunTag tone={tone}>
                    {
                      {
                        baseline: 'Baseline',
                        compared: 'Compared run',
                        other: 'Other run',
                      }[tone]
                    }
                  </RunTag>
                  <span className="cmp-run-name">{row.label}</span>
                  <small>{row.model}</small>
                </th>
                <td>
                  <strong>{percent(row.passRate)}</strong>
                  <Bar
                    value={row.passRate}
                    max={1}
                    tone={tone}
                    range={row.interval}
                  />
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
                  {misses > 0 && (
                    <button
                      type="button"
                      className="cmp-count"
                      aria-label={`${tests(misses)} missed by ${row.label}. Show them in the table`}
                      onClick={() =>
                        onOpen(
                          { missedBy: row.baseline ? 'baseline' : 'compared' },
                          row.baseline ? undefined : row.id,
                        )
                      }
                    >
                      {tests(misses)} missed
                    </button>
                  )}
                </td>
                <td>
                  <strong>{seconds(row.p50)}</strong>
                  <Bar value={row.p50} max={slowest} tone={tone} />
                  <small>
                    Median. 95% of replies within {seconds(row.p95)}
                  </small>
                </td>
                <td>
                  <strong>{dollars(row.costPer100)}</strong>
                  {sharedPrices && (
                    <Bar value={row.costPer100} max={dearest} tone={tone} />
                  )}
                  <small className="cmp-price-basis">{row.priceBasis}</small>
                </td>
                <td>
                  {row.costPerSuccess !== null
                    ? smallDollars(row.costPerSuccess)
                    : row.noPasses
                      ? 'No passed tasks'
                      : 'Not measured'}
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

function Changes({
  rows,
  missing,
  baselineLabel,
  comparedLabel,
  onOpen,
}: {
  rows: TestRow[]
  missing: number
  baselineLabel: string
  comparedLabel: string
  onOpen: OpenTests
}) {
  const counts = changeCounts(rows)
  const checks = missedChecks(rows)
  const checkCount = (
    check: (typeof checks)[number],
    side: Side,
    label: string,
  ) =>
    check[side] ? (
      <button
        type="button"
        className="cmp-count"
        aria-label={`${tests(check[side])} where ${label} missed this check. Show them in the table`}
        onClick={() => onOpen({ check: check.check, missedBy: side })}
      >
        {tests(check[side])}
      </button>
    ) : (
      <span className="cmp-quiet">None</span>
    )
  return (
    <section className="cmp-section" aria-labelledby="cmp-changes-title">
      <h2 id="cmp-changes-title">What changed, test by test</h2>
      <p>
        {comparedLabel} against {baselineLabel}. A test is better or worse only
        when every scored attempt passed on one side and none did on the other.
        Pick a count to see those tests.
      </p>
      <ul className="cmp-change-counts">
        {changeKinds.map((change) => (
          <li key={change}>
            <button
              type="button"
              disabled={!counts[change]}
              onClick={() => onOpen({ change })}
            >
              <strong>{counts[change]}</strong> <ChangeBadge change={change} />
            </button>
          </li>
        ))}
      </ul>
      {missing > 0 && <Missing rows={rows.length} missing={missing} />}
      {checks.length > 0 && (
        <table
          className="cmp-table cmp-checks"
          aria-label="Tests that missed each check"
        >
          <thead>
            <tr>
              <th scope="col">Check that failed</th>
              <th scope="col">{baselineLabel} (baseline)</th>
              <th scope="col">{comparedLabel}</th>
            </tr>
          </thead>
          <tbody>
            {checks.map((check) => (
              <tr key={check.check}>
                <th scope="row">
                  {check.check === 'unnamed'
                    ? 'Check not recorded'
                    : checkLabels[check.check]}
                </th>
                <td>{checkCount(check, 'baseline', baselineLabel)}</td>
                <td>{checkCount(check, 'compared', comparedLabel)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  )
}

export function Missing({ rows, missing }: { rows: number; missing: number }) {
  return (
    <p className="cmp-quiet">
      The report has results for {rows} of {rows + missing} tests. Older reports
      name only the tests that did not pass, so the other {missing} can’t be
      listed.
    </p>
  )
}

function DeltaTable({
  rows,
  baselineLabel,
}: {
  rows: DeltaRow[]
  baselineLabel: string
}) {
  // With one compared run the conclusion already carries its verdict.
  const several = rows.length > 1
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
            {several && (
              <VerdictBadge verdict={row.verdict} label={row.verdictLabel} />
            )}
          </div>
          {several && row.verdict !== 'inconclusive' && (
            <p className="cmp-quiet">{verdictMeaning[row.verdict]}</p>
          )}
          <dl>
            <div>
              <dt>Pass rate</dt>
              <dd>{change(row, row.passRate)}</dd>
            </div>
            <div>
              <dt>Typical reply time</dt>
              <dd>{change(row, row.latency)}</dd>
            </div>
            <div>
              <dt>Est. cost</dt>
              <dd>
                {row.comparison?.cost_comparison?.status === 'unavailable'
                  ? 'Not compared'
                  : change(row, row.cost)}
              </dd>
            </div>
          </dl>
          {several && (
            <p className="cmp-quiet cmp-price-basis">
              {costExplanation(row.comparison?.cost_comparison)}
            </p>
          )}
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
        Means from each run&rsquo;s evaluators. They are advisory and never
        change a verdict. A change is shown only when both runs were scored on
        the same scale by the same judge, or by the same version of your own
        evaluator.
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
                      <th scope="row">
                        {row.label}
                        {row.source && (
                          <span className="cmp-quality-source">
                            {row.source}
                          </span>
                        )}
                      </th>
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

export function SummaryView({
  report,
  runs,
  quality,
  metrics,
  deltas,
  delta,
  baseline,
  compared,
  changes,
  missed,
  headingRef,
  onOpen,
}: {
  report: ExperimentReport
  runs: CompareRun[]
  quality: Record<string, QualityDelta[]>
  metrics: SetupMetrics[]
  deltas: DeltaRow[]
  delta: DeltaRow
  baseline: SetupMetrics
  compared: SetupMetrics
  changes: { rows: TestRow[]; missing: number }
  // How many tests each run missed at least once.
  missed: (row: SetupMetrics) => number
  headingRef: HeadingRef
  onOpen: OpenTests
}) {
  const sharedPrices = deltas.every(
    (row) => row.comparison?.cost_comparison?.status === 'recorded',
  )
  return (
    <>
      <Conclusion
        rows={deltas}
        delta={delta}
        baseline={baseline}
        compared={compared}
        changes={changes}
        headingRef={headingRef}
        onOpen={onOpen}
      />
      <section className="cmp-section" aria-labelledby="cmp-setups-title">
        <h2 id="cmp-setups-title">Results by run</h2>
        <p>
          Bars in a column share one scale that starts at zero. The thin line
          over a pass bar is its 95% interval. Pass rates leave out request
          errors, as on the scorecard.
        </p>
        <SetupTable
          rows={metrics}
          sharedPrices={sharedPrices}
          comparedId={compared.id}
          missed={missed}
          onOpen={onOpen}
        />
      </section>
      <Caveats runs={runs} rows={metrics} delta={delta} report={report} />
      <Changes
        rows={changes.rows}
        missing={changes.missing}
        baselineLabel={baseline.label}
        comparedLabel={compared.label}
        onOpen={onOpen}
      />
      <section className="cmp-section" aria-labelledby="cmp-deltas-title">
        <h2 id="cmp-deltas-title">Changes against the baseline</h2>
        <p>
          Each verdict comes from the Lab’s verdict rules. “Within limits” means
          no regression was found; the rules never name a winner.
        </p>
        <DeltaTable rows={deltas} baselineLabel={baseline.label} />
      </section>
      {Object.keys(quality).length > 0 && (
        <QualityDeltas
          quality={quality}
          report={report}
          baselineLabel={baseline.label}
        />
      )}
      <section className="cmp-section" aria-labelledby="cmp-tradeoff-title">
        <h2 id="cmp-tradeoff-title">
          {sharedPrices ? 'Quality, speed and cost' : 'Quality and speed'}
        </h2>
        <TradeOffChart
          rows={metrics}
          comparedId={compared.id}
          showCost={sharedPrices}
        />
      </section>
    </>
  )
}
