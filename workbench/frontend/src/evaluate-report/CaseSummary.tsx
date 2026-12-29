import { traceTicks } from '../chat/trace/trace-model'
import type { ExperimentResult } from '../experiments'
import { runBreakdown, replyStrip, type ReplyStrip } from './case-summary'
import { ChartCard, StackedBar } from './charts'

const time = (ms: number) =>
  ms < 1000
    ? `${Math.round(ms)} ms`
    : `${(ms / 1000).toFixed(ms < 10000 ? 2 : 1)} s`

const place = (ms: number, max: number) =>
  `${3 + Math.min(1, Math.max(0, ms / max)) * 94}%`

// Dots on a time axis: the typical reply and the slow one, which is highlighted.
// These two percentiles describe the whole run.
function ReplyDots({ strip }: { strip: ReplyStrip }) {
  const { typicalMs, slowMs } = strip
  const max = Math.max(typicalMs ?? 0, slowMs ?? 0) * 1.1
  const ticks = traceTicks(max)
  const facts = [
    typicalMs != null && `Typical reply ${time(typicalMs)}`,
    slowMs != null && `Slowest 1 in 20 ${time(slowMs)}`,
  ].filter(Boolean)
  return (
    <>
      <svg
        className="ev-strip"
        height="44"
        role="img"
        aria-label={`Reply time on an axis from 0 to ${time(max)}. ${facts.join('. ')}.`}
      >
        <line className="ev-strip-axis" x1="3%" x2="97%" y1="18" y2="18" />
        {ticks.map((tick) => (
          <g key={tick.ms}>
            <line
              className="ev-strip-tick"
              x1={place(tick.ms, max)}
              x2={place(tick.ms, max)}
              y1="14"
              y2="22"
            />
            <text
              className="ev-strip-label"
              x={place(tick.ms, max)}
              y="39"
              textAnchor="middle"
            >
              {tick.label}
            </text>
          </g>
        ))}
        {typicalMs != null && (
          <circle
            className="ev-strip-dot"
            cx={place(typicalMs, max)}
            cy="18"
            r="5"
          />
        )}
        {slowMs != null && (
          <circle
            className="ev-strip-dot is-slow"
            cx={place(slowMs, max)}
            cy="18"
            r="7"
          />
        )}
      </svg>
      <ul className="ev-strip-legend">
        {typicalMs != null && (
          <li>
            <span className="ev-strip-key" aria-hidden="true" />
            Typical reply
            <span className="ev-mono">{time(typicalMs)}</span>
          </li>
        )}
        {slowMs != null && (
          <li>
            <span className="ev-strip-key is-slow" aria-hidden="true" />
            Slowest 1 in 20
            <span className="ev-mono">{time(slowMs)}</span>
          </li>
        )}
      </ul>
    </>
  )
}

// The visual summary above the cases list.
export function CaseSummary({ result }: { result: ExperimentResult | null }) {
  const runs = runBreakdown(result)
  const strip = replyStrip(result)
  if (!runs && !strip) return null
  return (
    <div className="ev-charts ev-case-summary">
      {runs && (
        <ChartCard
          title="Results of every question"
          hint={`${runs.total.toLocaleString('en-US')} ${runs.total === 1 ? 'question' : 'questions'} asked in all runs`}
        >
          <StackedBar
            label="Results of every question asked"
            segments={[
              {
                key: 'passed',
                label: 'Passed',
                value: runs.passed,
                tone: 'green',
              },
              {
                key: 'failed',
                label: 'Did not pass',
                value: runs.failed,
                tone: 'red',
              },
              {
                key: 'blocked',
                label: 'Blocked by content filter',
                value: runs.blocked,
                tone: 'amber',
              },
              {
                key: 'errored',
                label: 'No answer (error, not scored)',
                value: runs.errored,
                tone: 'violet',
              },
            ]}
          />
        </ChartCard>
      )}
      {strip && (
        <ChartCard
          title="Reply time"
          hint="Typical and slow reply times across the run."
        >
          <ReplyDots strip={strip} />
        </ChartCard>
      )}
    </div>
  )
}
