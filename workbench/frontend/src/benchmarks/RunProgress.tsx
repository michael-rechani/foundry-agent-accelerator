import { useEffect, useState, type ReactNode } from 'react'
import {
  caseLabel,
  caseOutcomeLabels,
  isFinal,
  percentDone,
  progressSentence,
  runTiming,
  unknownCostNote,
  usd,
  usdAtMost,
  type EvaluateRun,
} from '../evaluate'
import { seconds } from '../experiments'

function duration(seconds: number) {
  const minutes = Math.floor(seconds / 60)
  if (minutes >= 60) return `${Math.floor(minutes / 60)}h ${minutes % 60}m`
  return minutes ? `${minutes}m ${seconds % 60}s` : `${seconds}s`
}

export function RunProgress({
  run,
  children,
}: {
  run: EvaluateRun
  children?: ReactNode
}) {
  const live = !isFinal(run.state)
  const [now, setNow] = useState(Date.now)
  useEffect(() => {
    if (!live) return
    const timer = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [live])

  const { elapsed, remaining } = runTiming(run, now)
  const results = new Map(run.cases?.map((row) => [row.index, row]))
  const interruptedCall = run.state === 'interrupted' && run.inFlight
  // A repeat cut short isn't scored, so a run stopped inside its first repeat has no scorecard.
  const noRepeatFinished =
    !live && run.repeats > 1 && !run.report && run.progress.done > 0
  const counted = (run.spentUsd ?? 0) + (run.unknownCostEstimateUsd ?? 0)
  const showMeter =
    run.capUsd > 0 &&
    (run.unknownCostQuestions
      ? run.unknownCostEstimateUsd !== undefined
      : run.spentUsd !== null)
  return (
    <div className="eval-progress">
      <progress
        max={run.progress.total || 1}
        value={run.progress.done}
        aria-label="Test cases checked"
        aria-valuetext={`${percentDone(run)}% done`}
      />
      <div className="eval-live-controls">
        <p role="status" className="eval-progress-text">
          {progressSentence(run)}
        </p>
        {children}
      </div>
      <dl className="eval-live-metrics">
        <div>
          <dt>Elapsed</dt>
          <dd>{elapsed === null ? 'Not available' : duration(elapsed)}</dd>
        </div>
        {live && (
          <div>
            <dt>Estimated time left</dt>
            <dd>
              {remaining === null ? 'Not enough data' : duration(remaining)}
            </dd>
          </div>
        )}
        <div>
          <dt>Estimated token cost / cap</dt>
          <dd>
            {run.unknownCostQuestions && run.costAtMostUsd !== undefined
              ? `At most ${usdAtMost(run.costAtMostUsd)}`
              : run.spentUsd === null
                ? 'Unknown'
                : usd(run.spentUsd)}{' '}
            / {usd(run.capUsd)}
          </dd>
          {showMeter && (
            <meter
              max={run.capUsd}
              value={Math.min(counted, run.capUsd)}
              aria-label="Amount counted against the cap"
              aria-valuetext={`${usd(counted)} of ${usd(run.capUsd)}`}
            />
          )}
        </div>
      </dl>
      {(run.unknownCostQuestions > 0 || interruptedCall) && (
        <p className="eval-hint">
          {unknownCostNote(run)}
          {run.unknownCostEstimateUsd
            ? ` ${usdAtMost(run.unknownCostEstimateUsd)} of the cap is reserved for unknown costs.`
            : ''}
          {interruptedCall
            ? ' The question in flight may have incurred additional cost.'
            : ''}
        </p>
      )}
      {noRepeatFinished && (
        <p className="eval-hint">
          No repeat finished, so nothing was scored and there is no scorecard.
          Every question counts only when each one has been asked the same
          number of times. The cost of the answers that came back is in the
          spend above. To get a scorecard, start again and let the first repeat
          finish.
        </p>
      )}
      {run.cases && run.progress.total > 0 && (
        <CaseTable collapsed={!live && !!run.report}>
          <table className="eval-live-cases">
            <caption className={!live && run.report ? 'visually-hidden' : ''}>
              {live ? 'Case progress' : 'Saved case results'}
            </caption>
            <thead>
              <tr>
                <th scope="col">Case</th>
                <th scope="col">Outcome</th>
                <th scope="col">Latency</th>
                <th scope="col">Tokens (in / out)</th>
                <th scope="col">Estimated cost</th>
              </tr>
            </thead>
            <tbody>
              {Array.from({ length: run.progress.total }, (_, offset) => {
                const index = offset + 1
                const row = results.get(index)
                const inFlight = run.inFlight && index === run.progress.done + 1
                const filterStop =
                  row?.passed === true &&
                  row?.outcome === 'blocked_content_filter'
                return (
                  <tr key={index}>
                    <th scope="row">{caseLabel(run, index)}</th>
                    <td>
                      <span
                        className={
                          row
                            ? `exp-chip ${row.outcome === 'passed' || filterStop ? 'exp-chip-ok' : 'exp-chip-inconclusive'}`
                            : 'eval-hint'
                        }
                      >
                        {row
                          ? filterStop
                            ? 'Blocked by Foundry content filter'
                            : caseOutcomeLabels[row.outcome]
                          : live
                            ? inFlight
                              ? 'In progress'
                              : 'Waiting'
                            : 'Not completed'}
                      </span>
                    </td>
                    <td>
                      {row?.latencyMs == null
                        ? '—'
                        : seconds(row.latencyMs / 1000)}
                    </td>
                    <td>
                      {row
                        ? `${row.inputTokens ?? '—'} / ${row.outputTokens ?? '—'}`
                        : '—'}
                    </td>
                    <td>
                      {row?.estimatedCostUsd == null
                        ? '—'
                        : usd(row.estimatedCostUsd)}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </CaseTable>
      )}
    </div>
  )
}

// Once there is a scorecard, the per-case table stays closed until someone asks for it.
function CaseTable({
  collapsed,
  children,
}: {
  collapsed: boolean
  children: ReactNode
}) {
  if (!collapsed) return children
  return (
    <details className="eval-cases-more">
      <summary>Saved case results</summary>
      {children}
    </details>
  )
}
