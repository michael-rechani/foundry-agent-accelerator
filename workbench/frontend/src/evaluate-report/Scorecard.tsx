import { useId, useMemo, useState } from 'react'
import { CircleCheck } from 'lucide-react'
import { builtInSetName, withAgentNames } from '../agent-names'
import {
  NOT_MEASURED,
  dateLabel,
  dollars,
  errorSummary,
  evidenceWords,
  isQuickCheck,
  isUnmeasured,
  modeWords,
  percent,
  seconds,
  type ExperimentReport,
} from '../experiments'
import {
  BarList,
  ChartCard,
  ChartLowData,
  DeltaPill,
  KpiRow,
  KpiTile,
  LineChart,
  MIN_TREND_POINTS,
  Sparkline,
  StackedBar,
  statusAgainst,
  type DeltaTone,
} from './charts'
import { BasisBadge, ConfidenceBadge } from './ConfidenceBadge'
import { CaseRow } from './CaseTrace'
import { CaseSummary } from './CaseSummary'
import { allPassedTotal } from './case-summary'
import {
  agentName,
  caseOutcomes,
  type CaseOutcome,
  confidenceFor,
  latencyRows,
  metricBasis,
  modelSegments,
  answeredBy,
  originLabels,
  passRateLimit,
  quickCheckOutcomes,
  quickCheckTally,
  readinessFor,
  readinessLabels,
  readinessSentence,
  reliabilityRows,
  repeatSeries,
  storedVerdictNote,
  unmeasuredVerdictNote,
  tiles,
  kindRows,
  type KindRow,
  subjectOf,
  type ReportOrigin,
  type Subject,
} from './report-model'
import { ReportPanels } from './ReportPanels'
import type { RunQuality } from '../quality-scores'
import { ExportMenu } from './ExportMenu'
import { FailureHeatmap } from './FailureHeatmap'

const FIRST_CASES = 6
function Header({
  report,
  subject,
  origin,
  originNote,
  agentLabels,
  setups,
  onSetup,
}: {
  report: ExperimentReport
  subject: Subject
  origin: ReportOrigin | null
  originNote?: string
  agentLabels: Record<string, string>
  setups: Subject['setup'][]
  onSetup: (id: string) => void
}) {
  const { setup, comparison, result } = subject
  const setupId = useId()
  const quickCheck = isQuickCheck(report)
  const evidence = report.evidence_class
  const readiness = readinessFor(comparison?.verdict, evidence)
  const unmeasured = isUnmeasured(evidence)
  const storedNote = unmeasured ? null : storedVerdictNote(comparison)
  const unmeasuredNote = unmeasuredVerdictNote(comparison?.verdict, evidence)
  const confidence = confidenceFor(report, result)
  const compared = setup.id !== subject.reference.id
  const sub = [compared ? setup.label : null, setup.model]
    .filter(Boolean)
    .join(' \u00b7 ')
  const cases = result?.case_count || report.dataset.case_count
  const repeats = result?.repeats ?? 0
  const answered = quickCheck ? answeredBy(report, result) : null
  return (
    <header className="ev-header">
      <div className="ev-title">
        <h2 id="ev-scorecard-title">
          {agentName(setup, agentLabels, report.title)}
        </h2>
        {sub && <p className="ev-sub">{sub}</p>}
        <p className="ev-meta">
          {quickCheck ? (
            `${cases} ${cases === 1 ? 'question' : 'questions'} attempted`
          ) : (
            <>
              Test set{' '}
              {builtInSetName(report.dataset.id) ? (
                <span title={report.dataset.id}>
                  {builtInSetName(report.dataset.id)}
                </span>
              ) : (
                <code>{report.dataset.id}</code>
              )}
              {` \u00b7 ${cases} ${cases === 1 ? 'case' : 'cases'}`}
              {repeats > 0 &&
                ` \u00d7 ${repeats} ${repeats === 1 ? 'repeat' : 'repeats'}`}
            </>
          )}
          {` \u00b7 ${dateLabel(report.created_at)}`}
        </p>
        {answered && (
          <p className="ev-answered">
            Answered by <span>{answered}</span>
          </p>
        )}
        <div className="ev-tags">
          {origin && <span className="ev-tag">{originLabels[origin]}</span>}
          <span className="ev-tag">{modeWords[report.mode]}</span>
          {evidence && (
            <span className={unmeasured ? 'ev-tag ev-tag-caution' : 'ev-tag'}>
              {evidenceWords[evidence]}
            </span>
          )}
          {!quickCheck && <ConfidenceBadge confidence={confidence} />}
        </div>
        {originNote && <p className="ev-quiet">{originNote}</p>}
        {setups.length > 1 && (
          <label htmlFor={setupId} className="ev-field ev-setup-pick">
            Setup
            <select
              id={setupId}
              value={setup.id}
              onChange={(event) => onSetup(event.target.value)}
            >
              {setups.map((config) => (
                <option key={config.id} value={config.id}>
                  {config.label}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>
      {quickCheck ? (
        <div className="ev-readiness">
          <p className="ev-readiness-label">Indicative result</p>
          <p className="ev-readiness-text">
            A small live check, not a release decision. Review the outcomes
            below. Investigate missing answers before changing the agent.
          </p>
        </div>
      ) : (
        <div className={`ev-readiness ev-readiness-${readiness}`}>
          <p className="ev-readiness-label">{readinessLabels[readiness]}</p>
          <p className="ev-readiness-text">
            {readinessSentence(readiness, compared, evidence)}
          </p>
          {storedNote && <p className="ev-readiness-stored">{storedNote}</p>}
          {unmeasuredNote && (
            <p className="ev-readiness-stored">{unmeasuredNote}</p>
          )}
          {!unmeasured && comparison && comparison.reasons.length > 0 && (
            <ul className="ev-reasons">
              {comparison.reasons.map((reason) => (
                <li key={reason}>{reason}</li>
              ))}
            </ul>
          )}
        </div>
      )}
    </header>
  )
}

// A change the evidence can't confirm keeps its value but is not colored as good or bad.
const provenTone = (subject: Subject, tone: DeltaTone): DeltaTone =>
  subject.comparison?.verdict === 'inconclusive' ? 'neutral' : tone

function Tiles({
  subject,
  evidence,
  quickCheck,
  labRun,
}: {
  subject: Subject
  evidence: ExperimentReport['evidence_class']
  quickCheck: boolean
  labRun: boolean
}) {
  const list = tiles(
    subject.result,
    subject.comparison,
    subject.referenceResult,
  )
  const tally = quickCheckTally(quickCheck ? quickCheckOutcomes(subject) : [])
  const uncheckedNote = tally.uncheckedNote
  const values = {
    quality: quickCheck
      ? tally.checked || null
      : (subject.result?.pass_rate?.mean ?? null),
    speed: subject.result?.latency_s?.p50 ?? null,
    cost: subject.result?.cost_per_100_conversations_usd ?? null,
  }
  const partial = list.some(
    (item) => item.value === null && (!quickCheck || item.key !== 'quality'),
  )
  return (
    <section aria-label="Quality, speed and cost">
      <KpiRow>
        {list.map((item) => (
          <KpiTile
            key={item.key}
            icon={
              item.key === 'quality'
                ? 'quality'
                : item.key === 'speed'
                  ? 'speed'
                  : 'cost'
            }
            label={
              quickCheck
                ? {
                    quality: 'Checks passed',
                    speed: 'Reply time',
                    cost: 'Estimated token cost',
                  }[item.key]
                : labRun && item.key === 'quality'
                  ? 'Checks passed'
                  : item.label
            }
            tone={
              item.key === 'quality'
                ? 'teal'
                : item.key === 'speed'
                  ? 'blue'
                  : 'lime'
            }
            value={
              quickCheck && item.key === 'quality'
                ? tally.passed
                : (item.value ?? (
                    <span
                      className="ev-missing"
                      title="This report has no value for it"
                    >
                      {NOT_MEASURED}
                    </span>
                  ))
            }
            unit={
              quickCheck && item.key === 'quality'
                ? tally.checked
                  ? `of ${tally.checked} checked`
                  : 'answers checked'
                : labRun && item.key === 'quality'
                  ? ''
                  : item.unit
            }
            basis={
              <BasisBadge
                metric={item.label}
                basis={metricBasis(item.key, values[item.key], evidence)}
              />
            }
            note={
              quickCheck
                ? item.key === 'speed'
                  ? `First words: ${seconds(subject.result?.latency_s?.first_reply_p50 ?? null)}`
                  : item.key === 'quality'
                    ? uncheckedNote
                    : item.note
                : item.note
            }
            caption={item.delta}
            pill={
              item.pill && (
                <DeltaPill
                  text={item.pill.text}
                  tone={provenTone(subject, item.pill.tone)}
                  direction={item.pill.direction}
                  srContext="compared with the reference setup"
                />
              )
            }
            spark={
              item.series.length >= MIN_TREND_POINTS && (
                <Sparkline
                  label="Pass rate by repeat"
                  points={item.series}
                  format={percent}
                  clamp={[0, 1]}
                  tone="teal"
                />
              )
            }
          />
        ))}
      </KpiRow>
      {partial && (
        <p className="ev-banner" role="note">
          {subject.result
            ? 'This report left some measures out. They are marked as not measured, not as zero.'
            : 'This report has no results for this setup.'}
        </p>
      )}
    </section>
  )
}

function PassRateTrend({
  report,
  subject,
}: {
  report: ExperimentReport
  subject: Subject
}) {
  const { points: measured, unmeasured } = repeatSeries(subject.result)
  const limit = subject.comparison
    ? passRateLimit(report, subject.referenceResult)
    : null
  const points = limit
    ? measured.map((point) => ({
        ...point,
        status: statusAgainst(point.value, limit.value),
      }))
    : measured
  const title = 'Pass rate of each repeat'
  const notes = [
    unmeasured > 0
      ? `${unmeasured} ${unmeasured === 1 ? 'repeat was' : 'repeats were'} not measured, so no line is drawn.`
      : null,
    limit ? `${limit.label}: ${percent(limit.value)}.` : null,
  ].filter(Boolean)
  return (
    <ChartCard title={title} hint="Each repeat answers the whole test set once">
      {unmeasured === 0 && points.length >= MIN_TREND_POINTS ? (
        <LineChart
          title={title}
          points={points}
          format={percent}
          clamp={[0, 1]}
          threshold={limit ? { ...limit, better: 'above' } : null}
        />
      ) : (
        <ChartLowData
          title={title}
          points={points}
          format={percent}
          threshold={limit ? { ...limit, better: 'above' } : null}
          clamp={[0, 1]}
          note={notes.join(' ') || undefined}
        />
      )}
    </ChartCard>
  )
}

function ReplyTime({ subject }: { subject: Subject }) {
  const rows = latencyRows(subject.result, subject.referenceResult)
  const compared = subject.comparison !== null
  const hasReference = compared && rows.some((row) => row.reference !== null)
  return (
    <ChartCard
      title="Reply time"
      hint={
        hasReference
          ? 'Tick marks show the reference setup'
          : 'How long a reply takes, in seconds'
      }
    >
      <BarList
        label="Reply time"
        tone="blue"
        items={rows.map((row) => ({
          key: row.key,
          label: row.label,
          detail: row.detail,
          value: row.value,
          valueText: seconds(row.value),
          marker:
            compared && row.reference !== null
              ? {
                  value: row.reference,
                  label: 'Reference setup',
                  text: seconds(row.reference),
                }
              : null,
        }))}
      />
    </ChartCard>
  )
}

// Errors, timeouts, retries, time to first token, agreement across repeats and cost per passed question. Each
// cell says what was measured, why, and what to do when it's missing. Hidden for reports that predate it.
function Reliability({ subject }: { subject: Subject }) {
  const rows = reliabilityRows(subject.result)
  if (!rows) return null
  return (
    <ChartCard
      title="Reliability"
      hint="How dependable the agent was across every question asked"
      headingId="ev-reliability"
    >
      <dl className="ev-reliability">
        {rows.map((row) => (
          <div
            key={row.key}
            className={`ev-reliability-item is-${row.tone}`}
            data-key={row.key}
          >
            <dt>{row.label}</dt>
            <dd className="ev-reliability-value">
              {row.value ?? <span className="ev-missing">{NOT_MEASURED}</span>}
            </dd>
            <dd className="ev-reliability-detail">{row.detail}</dd>
          </div>
        ))}
      </dl>
    </ChartCard>
  )
}

function ModelsAnswered({ subject }: { subject: Subject }) {
  const segments = modelSegments(subject.result)
  if (!segments.length) return null
  return (
    <ChartCard
      title="Models the router picked"
      hint="Cases each model answered"
    >
      <StackedBar label="Cases each model answered" segments={segments} mono />
    </ChartCard>
  )
}

function Kinds({
  subject,
  rows,
  compared,
  wide,
}: {
  subject: Subject
  rows: KindRow[]
  compared: boolean
  wide: boolean
}) {
  if (!rows.length) return null
  return (
    <ChartCard
      title="Results by kind of test"
      hint={
        compared
          ? 'Pass rate for each kind of test. Tick marks show the reference setup'
          : 'Pass rate for each kind of test'
      }
      wide={wide}
    >
      <BarList
        label="Pass rate for each kind of test"
        max={1}
        items={rows.map((row) => ({
          key: row.name,
          label: (
            <>
              {row.title}
              {row.safety && (
                <span className="ev-tag ev-tag-quiet">Safety check</span>
              )}
            </>
          ),
          detail: (
            <>
              {row.cases !== null && (
                <span>{`${row.cases} ${row.cases === 1 ? 'case' : 'cases'}`}</span>
              )}
              {row.failedCases > 0 && (
                <span>{`${row.failedCases} not passed`}</span>
              )}
              {row.erroredCases > 0 && (
                <span>{`${row.erroredCases} with errors`}</span>
              )}
            </>
          ),
          value: row.rate,
          valueText: percent(row.rate),
          marker:
            compared && row.reference !== null
              ? {
                  value: row.reference,
                  label: 'Reference setup',
                  text: percent(row.reference),
                }
              : null,
          trailing: row.pill && (
            <DeltaPill
              text={row.pill.text}
              tone={provenTone(subject, row.pill.tone)}
              direction={row.pill.direction}
              srContext="compared with the reference setup"
            />
          ),
        }))}
      />
    </ChartCard>
  )
}

function passedDetail(total: number, filterStops: number | null | undefined) {
  // A safety attempt the content filter blocked passes without an answer.
  const noun = filterStops ? 'attempt' : 'answer'
  return total === 1
    ? `The 1 ${noun} passed.`
    : `All ${total.toLocaleString('en-US')} ${noun}s passed.`
}

function QuickCheckCases({ subject }: { subject: Subject }) {
  const outcomes = quickCheckOutcomes(subject)
  return (
    <section aria-labelledby="ev-quick-cases">
      <h3 id="ev-quick-cases">Question outcomes</h3>
      <p className="ev-quiet">
        Answer present checks for a reply. Answer contains checks for literal
        text, not correctness. Only returned answers are checked. When a reply
        hits the output limit, the check uses only the text it received. The Lab
        does not retain question or answer text.
      </p>
      {outcomes.length ? (
        <ol className="ev-cases">
          {outcomes.map(({ item, label, reason, status, checked }) => {
            const measurements = [
              item.latency_s == null
                ? 'Reply time unavailable'
                : `${seconds(item.latency_s)} measured`,
              item.cost_usd == null
                ? 'Cost unavailable'
                : `${dollars(item.cost_usd)} estimated`,
            ].join(' · ')
            const tokens =
              item.input_tokens == null || item.output_tokens == null
                ? 'Token counts unavailable'
                : `Reported tokens: ${item.input_tokens.toLocaleString()} input, ${item.output_tokens.toLocaleString()} output`
            return (
              <li key={label}>
                <details className="ev-case">
                  <summary>
                    <span className="ev-case-id">{label}</span>
                    <span className="ev-case-kind">{item.category}</span>
                    <span
                      className={`ev-status${status === 'Did not match' ? '' : ' ev-status-blocked'}`}
                    >
                      {checked && item.output_limited
                        ? `${status} · Output limit`
                        : status}
                    </span>
                  </summary>
                  <div className="ev-case-body">
                    <p>{measurements}</p>
                    <p>{tokens}</p>
                    {checked && item.output_limited && (
                      <p>
                        Hit Quick Check's output limit. Only the returned text
                        was checked.
                      </p>
                    )}
                    {reason && <p>{reason}</p>}
                  </div>
                </details>
              </li>
            )
          })}
        </ol>
      ) : (
        <p className="ev-quiet">
          Per-question measurements are unavailable for this report.
        </p>
      )}
    </section>
  )
}

function Cases({ subject }: { subject: Subject }) {
  const [all, setAll] = useState(false)
  const found = caseOutcomes(subject.result?.failed_cases ?? [])
  const outcomes = found.filter((row) => row.status !== 'error')
  // Cases that only timed out or errored had no check run, so they are listed apart.
  const errored = found.filter((row) => row.status === 'error')
  const shown = all ? outcomes : outcomes.slice(0, FIRST_CASES)
  const blocked = outcomes.some((row) => row.blockedCount > 0)
  const passedTotal = allPassedTotal(subject.result)
  const caseRow = (row: CaseOutcome) => (
    <li key={`${row.category}/${row.caseId}`}>
      <CaseRow row={row} setup={subject.setup} result={subject.result} />
    </li>
  )
  return (
    <section aria-labelledby="ev-cases">
      <h3 id="ev-cases">
        {outcomes.length > 0 ? 'Cases that did not pass' : 'Case results'}
        {outcomes.length > 0 && (
          <span className="ev-count">{outcomes.length}</span>
        )}
      </h3>
      {found.length > 0 && <CaseSummary result={subject.result} />}
      {found.length === 0 ? (
        passedTotal !== null ? (
          <div className="ev-allclear">
            <CircleCheck size={18} aria-hidden="true" />
            <div>
              <strong>Every case passed</strong>
              <p>
                {passedDetail(passedTotal, subject.result?.safety_filter_stops)}
              </p>
            </div>
          </div>
        ) : subject.result ? (
          <p className="ev-quiet">
            No failed cases are listed, but this report does not show that every
            case was run and passed.
          </p>
        ) : (
          <p className="ev-quiet">This report has no results for this setup.</p>
        )
      ) : outcomes.length === 0 ? (
        <p className="ev-quiet">No case failed a check.</p>
      ) : (
        <>
          {blocked && (
            <p className="ev-quiet">
              Blocked means the platform&rsquo;s content filter stopped the case
              before the agent answered. It counts as not passed, but it is not
              a mistake by the agent.
            </p>
          )}
          <ul className="ev-cases">{shown.map(caseRow)}</ul>
          {outcomes.length > FIRST_CASES && (
            <button
              type="button"
              className="ev-button"
              aria-expanded={all}
              onClick={() => setAll((value) => !value)}
            >
              {all ? 'Show fewer' : `Show all ${outcomes.length}`}
            </button>
          )}
        </>
      )}
      {errored.length > 0 && (
        <>
          <h4>
            Timeouts and errors, not scored
            <span className="ev-count">{errored.length}</span>
          </h4>
          <p className="ev-quiet">
            No complete answer came back for these attempts, so no check was run
            on them.
            {errorSummary(subject.result) &&
              ' They are left out of the pass rate.'}
          </p>
          <ul className="ev-cases">{errored.map(caseRow)}</ul>
        </>
      )}
    </section>
  )
}

// The scorecard of one agent setup: readiness, the three numbers, the cases that did not pass, results by kind of test and the closed panels.
export function Scorecard({
  report: recorded,
  setupId = '',
  origin,
  originNote,
  agentLabels = {},
  onSetup,
  keptTextRunId = '',
  quality,
}: {
  report: ExperimentReport
  // The setup to show; an empty or unknown id shows the first one with a verdict.
  setupId?: string
  origin: ReportOrigin | null
  originNote?: string
  agentLabels?: Record<string, string>
  onSetup: (id: string) => void
  keptTextRunId?: string
  quality?: RunQuality
}) {
  const report = useMemo(() => withAgentNames(recorded), [recorded])
  const subject = subjectOf(report, setupId)
  const quickCheck = isQuickCheck(report)
  const setups = report.configs.filter(
    (config) => config.id !== subject.reference.id,
  )
  const kinds = kindRows(
    report,
    subject.result,
    subject.referenceResult,
    subject.comparison,
  )
  const hasModels = modelSegments(subject.result).length > 0
  return (
    <article className="ev-scorecard" aria-labelledby="ev-scorecard-title">
      <Header
        report={report}
        subject={subject}
        origin={origin}
        originNote={originNote}
        agentLabels={agentLabels}
        setups={setups}
        onSetup={onSetup}
      />
      <ExportMenu
        report={recorded}
        setupId={subject.setup.id}
        origin={origin}
        agentLabels={agentLabels}
      />
      <Tiles
        subject={subject}
        evidence={report.evidence_class}
        quickCheck={quickCheck}
        labRun={origin === 'lab'}
      />
      <Reliability subject={subject} />
      <FailureHeatmap
        key={report.experiment_id}
        report={report}
        origin={origin}
        keptTextRunId={origin === 'lab' ? keptTextRunId : ''}
      />
      {quickCheck ? (
        <QuickCheckCases subject={subject} />
      ) : (
        <>
          <section className="ev-charts" aria-label="Charts">
            <PassRateTrend report={report} subject={subject} />
            <ReplyTime subject={subject} />
            <Kinds
              subject={subject}
              rows={kinds}
              compared={subject.comparison !== null}
              wide={!hasModels}
            />
            <ModelsAnswered subject={subject} />
          </section>
          <Cases subject={subject} />
        </>
      )}
      <ReportPanels
        report={report}
        subject={subject}
        kinds={kinds}
        quality={quality}
      />
    </article>
  )
}
