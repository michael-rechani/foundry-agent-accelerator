import { ArrowLeft, ChevronLeft, ChevronRight } from 'lucide-react'
import type { ReactNode } from 'react'
import { TraceView } from '../../chat/trace/TraceView'
import {
  categoryTitles,
  seconds,
  whole,
  type ExperimentReport,
} from '../../experiments'
import {
  CaseChecks,
  KeptCaseText,
  Mark,
  RecordedCaseText,
} from '../../evaluate-report/CaseEvidence'
import { buildAttemptTrace } from '../../evaluate-report/case-trace'
import { useKeptText } from '../../evaluate-report/kept-text'
import {
  caseName,
  caseSubject,
  heatmapLabels,
  type ReportOrigin,
} from '../../evaluate-report/report-model'
import type { SetupMetrics } from './compare-model'
import {
  activeFilterCount,
  attemptAt,
  repeatsOf,
  sideResult,
  smallDollars,
  tellingRepeat,
  type Attempt,
  type Side,
  type TestFilters,
  type TestRow,
} from './compare-tests'
import { Bar, ChangeBadge, RunTag } from './parts'

const sides: Side[] = ['baseline', 'compared']
const tags = { baseline: 'Baseline', compared: 'Compared run' }
const repeatName = (repeat: number | null) =>
  repeat === null ? 'Repeat not recorded' : `Repeat ${repeat}`

type KeptSlot = ReturnType<typeof useKeptText>

function SideAnswerText({
  row,
  attempt,
  origin,
  slot,
}: {
  row: TestRow
  attempt: Attempt | null
  origin: ReportOrigin
  slot: KeptSlot
}) {
  if (!attempt)
    return <p className="ev-quiet">There is no attempt to show text for.</p>
  if (origin !== 'lab')
    return <RecordedCaseText cell={attempt.cell} origin={origin} />
  const { kept, remove, retry } = slot
  if (kept.state === 'gone')
    return (
      <p className="ev-quiet">
        Answer text isn’t available for this run. The Lab doesn’t save it unless
        the person who runs the check asks to keep it, and then only they can
        see it, for a limited time. The recorded checks and measures are still
        available below.
      </p>
    )
  // An attempt without a repeat number can't be matched to one kept answer.
  if (kept.state === 'ready' && attempt.repeat === null)
    return (
      <p className="ev-quiet">
        Text was kept for this run, but this attempt has no repeat number to
        match it to.
      </p>
    )
  return (
    <KeptCaseText
      caseId={row.caseId}
      repeat={attempt.repeat}
      kept={kept}
      onDelete={remove}
      onRetry={retry}
    />
  )
}

// Mounted once per run pair, so moving between tests never asks the Lab for the same text again.
function AnswerSection({
  runs,
  row,
  attempts,
  origin,
}: {
  runs: Record<Side, SetupMetrics>
  row: TestRow
  attempts: Record<Side, Attempt | null>
  origin: ReportOrigin
}) {
  const lab = origin === 'lab'
  const slots: Record<Side, KeptSlot> = {
    baseline: useKeptText(lab ? runs.baseline.id : ''),
    compared: useKeptText(lab ? runs.compared.id : ''),
  }
  const bothGone =
    lab &&
    attempts.baseline !== null &&
    attempts.compared !== null &&
    slots.baseline.kept.state === 'gone' &&
    slots.compared.kept.state === 'gone'

  return (
    <section className="cmp-pair" aria-label="Question and answer">
      <h3>Question and answer</h3>
      {bothGone ? (
        <p className="ev-quiet cmp-answer-note">
          Answer text isn’t available for either run. The Lab doesn’t save it
          unless the person who runs the check asks to keep it, and then only
          they can see it, for a limited time. The recorded checks and measures
          are still available below.
        </p>
      ) : (
        <div>
          {sides.map((side) => (
            <div
              key={runs[side].id}
              role="group"
              aria-label={`${tags[side]}: ${runs[side].label}`}
              className={`cmp-pair-side cmp-tone-${side}`}
            >
              <SideAnswerText
                row={row}
                attempt={attempts[side]}
                origin={origin}
                slot={slots[side]}
              />
            </div>
          ))}
        </div>
      )}
    </section>
  )
}

function Measures({
  attempt,
  slowest,
  dearest,
  side,
}: {
  attempt: Attempt
  slowest: number
  dearest: number
  side: Side
}) {
  const found = attempt.cell.measurement
  const count = (value: number | null | undefined) =>
    value == null ? 'Not recorded' : whole(value)
  const time = found?.latency_s ?? null
  const cost = found?.cost_usd ?? null
  return (
    <dl className="cmp-measures">
      <div>
        <dt>Reply time</dt>
        <dd>
          <strong>{time === null ? 'Not recorded' : seconds(time)}</strong>
          <Bar value={time} max={slowest} tone={side} />
        </dd>
      </div>
      <div>
        <dt>Est. cost</dt>
        <dd>
          <strong>{cost === null ? 'Not recorded' : smallDollars(cost)}</strong>
          <Bar value={cost} max={dearest} tone={side} />
        </dd>
      </div>
      <div>
        <dt>Tokens in / out</dt>
        <dd>
          {found?.input_tokens == null && found?.output_tokens == null
            ? 'Not recorded'
            : `${count(found.input_tokens)} / ${count(found.output_tokens)}`}
        </dd>
      </div>
      <div>
        <dt>Tool calls</dt>
        <dd>{count(found?.tool_calls)}</dd>
      </div>
    </dl>
  )
}

export function SideBySide({
  report,
  origin,
  all,
  shown,
  filters,
  test,
  repeat,
  baseline,
  compared,
  onTest,
  onRepeat,
  onTable,
  onClear,
  linked,
  onShow,
}: {
  report: ExperimentReport
  origin: ReportOrigin
  // Every test of these two runs, filtered out or not.
  all: TestRow[]
  // The Table's tests in the Table's order, so previous and next follow what was on screen.
  shown: TestRow[]
  filters: TestFilters
  test: string
  repeat: number | null | undefined
  baseline: SetupMetrics
  compared: SetupMetrics
  onTest: (test: string) => void
  onRepeat: (repeat: number | null) => void
  onTable: (test?: string) => void
  onClear: () => void
  // The test and repeat came from a link, so another one must never stand in for them.
  linked: boolean
  // Leaves the link behind and opens this test, clearing the filters if asked.
  onShow: (test: string, clear: boolean) => void
}) {
  const found = shown.findIndex((row) => row.key === test)
  const at = Math.max(0, found)
  const row = shown[at]
  const first = row ?? all[0]
  if (linked && test !== '' && found < 0 && first) {
    // In the comparison, but left out by the link's filters.
    const filtered = all.find((item) => item.key === test)
    return (
      <section className="cmp-section" aria-labelledby="cmp-side-title">
        <h2 id="cmp-side-title" tabIndex={-1}>
          The test in this link isn’t here
        </h2>
        <p>
          {filtered
            ? 'The link’s filters leave it out.'
            : 'The link doesn’t match any test in this comparison.'}
        </p>
        <button
          type="button"
          className="ev-button"
          onClick={() => onShow((filtered ?? first).key, !!filtered || !row)}
        >
          {filtered ? 'Show it without the filters' : 'Show the first test'}
        </button>
      </section>
    )
  }
  if (!row)
    return (
      <section className="cmp-section" aria-labelledby="cmp-side-title">
        <h2 id="cmp-side-title" tabIndex={-1}>
          No test to show side by side
        </h2>
        {activeFilterCount(filters) > 0 ? (
          <>
            <p>No tests match the filters set in Table.</p>
            <button type="button" className="ev-button" onClick={onClear}>
              Clear filters
            </button>
          </>
        ) : (
          <p>
            The saved reports hold only totals, so there are no tests to open.
          </p>
        )}
      </section>
    )

  const repeats = repeatsOf(row)
  if (linked && repeat !== undefined && !repeats.includes(repeat))
    return (
      <section className="cmp-section" aria-labelledby="cmp-side-title">
        <h2 id="cmp-side-title" tabIndex={-1}>
          The repeat in this link isn’t recorded for {caseName(row.caseId)}
        </h2>
        <p>The test is in this comparison, but not that repeat of it.</p>
        <button
          type="button"
          className="ev-button"
          onClick={() => onShow(row.key, false)}
        >
          Show this test
        </button>
      </section>
    )
  const chosen =
    repeat !== undefined && repeats.includes(repeat)
      ? repeat
      : tellingRepeat(row)
  const runs = { baseline, compared }
  const attempts = {
    baseline: attemptAt(row.baseline, chosen),
    compared: attemptAt(row.compared, chosen),
  }
  const largest = (field: 'latency_s' | 'cost_usd') =>
    Math.max(
      0,
      ...sides.map((side) => attempts[side]?.cell.measurement?.[field] ?? 0),
    )
  const slowest = largest('latency_s')
  const dearest = largest('cost_usd')
  const kind = categoryTitles[row.category] ?? row.category
  const modelOf = (id: string) =>
    report.configs.find((config) => config.id === id)?.model.trim() || null

  // One section, with the same evidence for both runs next to each other.
  const both = (
    title: string,
    body: (side: Side, attempt: Attempt) => ReactNode,
    className = '',
  ) => (
    <section className={`cmp-pair ${className}`} aria-label={title}>
      <h3>{title}</h3>
      <div>
        {sides.map((side) => (
          <div
            key={side}
            role="group"
            aria-label={`${tags[side]}: ${runs[side].label}`}
            className={`cmp-pair-side cmp-tone-${side}`}
          >
            {attempts[side] ? (
              body(side, attempts[side])
            ) : (
              <p className="ev-quiet">
                {runs[side].label} has no recorded attempt here.
              </p>
            )}
          </div>
        ))}
      </div>
    </section>
  )

  return (
    <div className="cmp-section cmp-side">
      <div className="cmp-side-nav">
        <button
          type="button"
          className="ev-button"
          onClick={() => onTable(row.key)}
        >
          <ArrowLeft size={15} aria-hidden="true" /> Back to table
        </button>
        <p role="status">
          Test {at + 1} of {shown.length}
          <span className="visually-hidden">: {caseName(row.caseId)}</span>
          {activeFilterCount(filters) > 0 && ' that match the filters'}
        </p>
        <button
          type="button"
          className="ev-button"
          aria-disabled={at === 0}
          onClick={() => at > 0 && onTest(shown[at - 1].key)}
        >
          <ChevronLeft size={15} aria-hidden="true" /> Previous test
        </button>
        <button
          type="button"
          className="ev-button"
          aria-disabled={at === shown.length - 1}
          onClick={() => at < shown.length - 1 && onTest(shown[at + 1].key)}
        >
          Next test <ChevronRight size={15} aria-hidden="true" />
        </button>
      </div>
      <header className="cmp-side-head">
        <h2 tabIndex={-1}>{caseName(row.caseId)}</h2>
        <span className="cmp-quiet">{kind}</span>
        <ChangeBadge change={row.change} />
        {row.reason && <p className="cmp-quiet">{row.reason}</p>}
      </header>
      {repeats.length > 1 && (
        <div className="cmp-repeats">
          <div role="group" aria-label="Repeat">
            {repeats.map((item) => (
              <button
                key={item ?? 'none'}
                type="button"
                aria-pressed={item === chosen}
                onClick={() => onRepeat(item)}
              >
                {repeatName(item)}
                {sides.map((side) => {
                  const found = attemptAt(row[side], item)
                  return (
                    <span key={side} className={`cmp-tone-${side}`}>
                      <Mark outcome={found?.cell.outcome ?? 'not_checked'} />
                      <span className="visually-hidden">
                        , {tags[side].toLowerCase()}:{' '}
                        {heatmapLabels[found?.cell.outcome ?? 'not_checked']}
                      </span>
                    </span>
                  )
                })}
              </button>
            ))}
          </div>
          <p className="cmp-quiet">
            Marks show the baseline, then the compared run. Each run did its
            repeats separately, so attempts with the same number aren’t a
            matched pair.
          </p>
        </div>
      )}
      <div className="cmp-side-runs">
        {sides.map((side) => (
          <div key={side} className={`cmp-tone-${side}`}>
            <RunTag tone={side}>{tags[side]}</RunTag>
            <strong>{runs[side].label}</strong>
            <small>
              {sideResult(row[side])}
              {row[side].errors > 0 &&
                ` · ${row[side].errors} request ${row[side].errors === 1 ? 'error' : 'errors'}`}
            </small>
          </div>
        ))}
      </div>
      <AnswerSection
        key={`${runs.baseline.id}|${runs.compared.id}`}
        runs={runs}
        row={row}
        attempts={attempts}
        origin={origin}
      />
      {both('Outcome and checks', (_, { cell }) => (
        <>
          <p className="cmp-outcome">
            <Mark outcome={cell.outcome} />{' '}
            <strong>{heatmapLabels[cell.outcome]}</strong>
          </p>
          <CaseChecks cell={cell} />
        </>
      ))}
      {both('Time and cost', (side, attempt) => (
        <Measures
          attempt={attempt}
          side={side}
          slowest={slowest}
          dearest={dearest}
        />
      ))}
      {both(
        'Recorded steps',
        (side, attempt) => (
          <TraceView
            key={`${row.key}|${chosen}|${runs[side].id}`}
            title={`Trace of ${caseSubject(row.caseId)}, ${tags[side].toLowerCase()}`}
            trace={buildAttemptTrace(attempt.cell, {
              caseId: row.caseId,
              kindTitle: kind,
              repeat: attempt.repeat,
              model: modelOf(runs[side].id),
            })}
          />
        ),
        'cmp-side-trace',
      )}
    </div>
  )
}
