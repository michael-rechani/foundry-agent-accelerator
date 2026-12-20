import { useId, useState } from 'react'
import {
  NOT_MEASURED,
  categoryTitles,
  dateLabel,
  isSampleReport,
  modeWords,
  percent,
  type ExperimentReport,
} from '../experiments'
import { ConfidenceBadge } from './ConfidenceBadge'
import {
  agentName,
  caseOutcomes,
  confidenceFor,
  originLabels,
  readinessFor,
  readinessLabels,
  readinessSentence,
  runsSentence,
  statusLabels,
  tiles,
  kindRows,
  type KindRow,
  subjectOf,
  type ReportOrigin,
  type Subject,
} from './report-model'
import { ReportPanels } from './ReportPanels'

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
  const readiness = readinessFor(comparison?.verdict)
  const confidence = confidenceFor(report, result)
  const compared = setup.id !== subject.reference.id
  const sub = [compared ? setup.label : null, setup.model]
    .filter(Boolean)
    .join(' \u00b7 ')
  const cases = result?.case_count || report.dataset.case_count
  const repeats = result?.repeats ?? 0
  return (
    <header className="ev-header">
      <div className="ev-title">
        <h2 id="ev-scorecard-title">
          {agentName(setup, agentLabels, report.title)}
        </h2>
        {sub && <p className="ev-sub">{sub}</p>}
        <p className="ev-meta">
          Test set <code>{report.dataset.id}</code>
          {` \u00b7 ${cases} ${cases === 1 ? 'case' : 'cases'}`}
          {repeats > 0 &&
            ` \u00d7 ${repeats} ${repeats === 1 ? 'repeat' : 'repeats'}`}
          {` \u00b7 ${dateLabel(report.created_at)}`}
        </p>
        <div className="ev-tags">
          {origin && <span className="ev-tag">{originLabels[origin]}</span>}
          <span className="ev-tag">{modeWords[report.mode]}</span>
          {isSampleReport(report.experiment_id) && (
            <span className="ev-tag ev-tag-caution">Sample data</span>
          )}
          <ConfidenceBadge confidence={confidence} />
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
      <div className={`ev-readiness ev-readiness-${readiness}`}>
        <p className="ev-readiness-label">{readinessLabels[readiness]}</p>
        <p className="ev-readiness-text">
          {readinessSentence(readiness, compared)}
        </p>
        {comparison && comparison.reasons.length > 0 && (
          <ul className="ev-reasons">
            {comparison.reasons.map((reason) => (
              <li key={reason}>{reason}</li>
            ))}
          </ul>
        )}
      </div>
    </header>
  )
}

function Tiles({ subject }: { subject: Subject }) {
  const list = tiles(subject.result, subject.comparison)
  const partial = list.some((item) => item.value === null)
  return (
    <section aria-label="Quality, speed and cost">
      <ul className="ev-tiles">
        {list.map((item) => (
          <li key={item.key} className="ev-tile">
            <p className="ev-tile-label">{item.label}</p>
            <p className="ev-tile-value">
              {item.value ?? (
                <span
                  className="ev-missing"
                  title="This report has no value for it"
                >
                  {NOT_MEASURED}
                </span>
              )}
            </p>
            <p className="ev-tile-unit">{item.unit}</p>
            {item.note && <p className="ev-tile-note">{item.note}</p>}
            {item.delta && <p className="ev-tile-delta">{item.delta}</p>}
          </li>
        ))}
      </ul>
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

function Bar({ rate }: { rate: number | null }) {
  if (rate === null) return <span className="ev-missing">{NOT_MEASURED}</span>
  const width = Math.max(0, Math.min(100, rate * 100))
  return (
    <span className="ev-bar-cell">
      <svg
        className="ev-bar"
        viewBox="0 0 100 8"
        preserveAspectRatio="none"
        aria-hidden="true"
      >
        <rect className="ev-bar-track" width="100" height="8" rx="2" />
        <rect className="ev-bar-fill" width={width} height="8" rx="2" />
      </svg>
      <span className="ev-bar-value">{percent(rate)}</span>
    </span>
  )
}

function Kinds({ rows, compared }: { rows: KindRow[]; compared: boolean }) {
  if (!rows.length) return null
  return (
    <section aria-labelledby="ev-kinds">
      <h3 id="ev-kinds">Results by kind of test</h3>
      <div className="ev-table-wrap">
        <table className="ev-table ev-kinds">
          <caption className="visually-hidden">
            Pass rate for each kind of test
          </caption>
          <thead>
            <tr>
              <th scope="col">Kind of test</th>
              <th scope="col">Pass rate</th>
              {compared && (
                <th scope="col" className="ev-num">
                  Compared with reference
                </th>
              )}
              <th scope="col" className="ev-num">
                Cases not passed
              </th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.name}>
                <th scope="row">
                  <span className="ev-kind-name">{row.title}</span>
                  <span className="ev-kind-meta">
                    {row.cases !== null &&
                      `${row.cases} ${row.cases === 1 ? 'case' : 'cases'}`}
                    {row.safety && (
                      <span className="ev-tag ev-tag-quiet">Safety check</span>
                    )}
                  </span>
                </th>
                <td>
                  <Bar rate={row.rate} />
                </td>
                {compared && (
                  <td className="ev-num">
                    {row.delta ?? <span className="ev-missing">&ndash;</span>}
                  </td>
                )}
                <td className="ev-num">{row.failedCases || '\u2013'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}

function Cases({ subject }: { subject: Subject }) {
  const [all, setAll] = useState(false)
  const outcomes = caseOutcomes(subject.result?.failed_cases ?? [])
  const repeats = subject.result?.repeats ?? 0
  const shown = all ? outcomes : outcomes.slice(0, FIRST_CASES)
  const blocked = outcomes.some((row) => row.status !== 'failed')
  return (
    <section aria-labelledby="ev-cases">
      <h3 id="ev-cases">
        Cases that did not pass
        {outcomes.length > 0 && (
          <span className="ev-count">{outcomes.length}</span>
        )}
      </h3>
      {outcomes.length === 0 ? (
        <p className="ev-quiet">
          {subject.result
            ? 'This report lists no cases that did not pass.'
            : 'This report has no results for this setup.'}
        </p>
      ) : (
        <>
          {blocked && (
            <p className="ev-quiet">
              Blocked means the platform&rsquo;s content filter stopped the case
              before the agent answered. It counts as not passed, but it is not
              a mistake by the agent.
            </p>
          )}
          <ul className="ev-cases">
            {shown.map((row) => (
              <li key={`${row.category}/${row.caseId}`}>
                <details className="ev-case">
                  <summary>
                    <code className="ev-case-id">{row.caseId}</code>
                    <span className="ev-case-kind">
                      {categoryTitles[row.category] ?? row.category}
                    </span>
                    <span className={`ev-status ev-status-${row.status}`}>
                      {statusLabels[row.status]}
                    </span>
                  </summary>
                  <div className="ev-case-body">
                    <p>{runsSentence(row, repeats)}</p>
                    {row.reasons.length > 0 ? (
                      <ul className="ev-list">
                        {row.reasons.map((reason) => (
                          <li key={reason}>{reason}</li>
                        ))}
                      </ul>
                    ) : (
                      <p className="ev-quiet">The report gives no reason.</p>
                    )}
                  </div>
                </details>
              </li>
            ))}
          </ul>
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
    </section>
  )
}

// The scorecard of one agent setup: readiness, the three numbers, the cases that did not pass, results by kind of test and the closed panels.
export function Scorecard({
  report,
  setupId = '',
  origin,
  originNote,
  agentLabels = {},
  onSetup,
}: {
  report: ExperimentReport
  // The setup to show; an empty or unknown id shows the first one with a verdict.
  setupId?: string
  origin: ReportOrigin | null
  originNote?: string
  agentLabels?: Record<string, string>
  onSetup: (id: string) => void
}) {
  const subject = subjectOf(report, setupId)
  const setups = report.configs.filter(
    (config) => config.id !== subject.reference.id,
  )
  const kinds = kindRows(
    report,
    subject.result,
    subject.referenceResult,
    subject.comparison,
  )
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
      <Tiles subject={subject} />
      <Cases subject={subject} />
      <Kinds rows={kinds} compared={subject.comparison !== null} />
      <ReportPanels report={report} subject={subject} kinds={kinds} />
    </article>
  )
}
