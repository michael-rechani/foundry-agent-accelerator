import { useId, type ReactNode } from 'react'
import {
  barAxis,
  dollars,
  percent,
  range,
  rateAxis,
  scaleTo,
  seconds,
  ticks,
  type ChartRow,
} from './experiments'

// Charts are drawn as plain SVG. Every value is also written out as text,
// so the charts add a picture but never carry information alone.

const WIDTH = 720
const LABEL_WIDTH = 30
const PLOT_LEFT = 236
const PLOT_RIGHT = 500
const VALUE_LEFT = 516
const ROW_HEIGHT = 36
const TOP = 6

const clip = (text: string, size = LABEL_WIDTH) =>
  text.length > size ? `${text.slice(0, size - 1)}\u2026` : text

type Axis = {
  from: number
  to: number
  ticks: number[]
  format: (value: number) => string
  label: string
}

type Line = {
  row: ChartRow
  text: string
  shape: (y: number, at: (value: number) => number) => ReactNode
}

function Mark({ x, y, baseline }: { x: number; y: number; baseline: boolean }) {
  return baseline ? (
    <path
      className="exp-mark"
      d={`M${x} ${y - 8}L${x + 8} ${y}L${x} ${y + 8}L${x - 8} ${y}Z`}
    />
  ) : (
    <circle className="exp-mark" cx={x} cy={y} r={6} />
  )
}

function RowsChart({
  title,
  summary,
  axis,
  lines,
}: {
  title: string
  summary: string
  axis: Axis
  lines: Line[]
}) {
  const id = useId()
  const at = (value: number) =>
    scaleTo(value, [axis.from, axis.to], [PLOT_LEFT, PLOT_RIGHT])
  const bottom = TOP + lines.length * ROW_HEIGHT
  return (
    <svg
      className="exp-svg"
      role="img"
      viewBox={`0 0 ${WIDTH} ${bottom + 36}`}
      aria-labelledby={`${id}-title ${id}-summary`}
    >
      <title id={`${id}-title`}>{title}</title>
      <desc id={`${id}-summary`}>{summary}</desc>
      {axis.ticks.map((tick) => (
        <g key={tick}>
          <line
            className="exp-grid"
            x1={at(tick)}
            x2={at(tick)}
            y1={TOP}
            y2={bottom}
          />
          <text
            className="exp-tick"
            x={at(tick)}
            y={bottom + 15}
            textAnchor="middle"
          >
            {axis.format(tick)}
          </text>
        </g>
      ))}
      <text
        className="exp-axis-title"
        x={(PLOT_LEFT + PLOT_RIGHT) / 2}
        y={bottom + 31}
        textAnchor="middle"
      >
        {axis.label}
      </text>
      {lines.map((line, index) => {
        const y = TOP + index * ROW_HEIGHT + ROW_HEIGHT / 2
        return (
          <g key={line.row.id} className={`exp-tone-${line.row.tone}`}>
            <text
              className={
                line.row.baseline ? 'exp-label exp-label-baseline' : 'exp-label'
              }
              x={0}
              y={y + 4}
            >
              {clip(line.row.name)}
            </text>
            {line.shape(y, at)}
            <text className="exp-value" x={VALUE_LEFT} y={y + 4}>
              {line.text}
            </text>
          </g>
        )
      })}
    </svg>
  )
}

function Missing({ names, what }: { names: string[]; what: string }) {
  return names.length ? (
    <p className="table-note">
      Not shown because {what} was not measured: {names.join(', ')}.
    </p>
  ) : null
}

const summarize = (lines: Line[]) =>
  lines.map((line) => `${line.row.name}: ${line.text}`).join('. ')

export function QualityChart({ rows }: { rows: ChartRow[] }) {
  const measured = rows.filter((row) => row.result?.pass_rate?.mean != null)
  const values = measured.flatMap((row) => {
    const rate = row.result?.pass_rate
    return [rate?.mean, rate?.min, rate?.max].filter(
      (item): item is number => typeof item === 'number',
    )
  })
  const axis = rateAxis(values)
  const lines: Line[] = measured.map((row) => {
    const rate = row.result!.pass_rate!
    const spread = range(rate.min, rate.max)
    return {
      row,
      text: spread
        ? `${percent(rate.mean)} (${spread})`
        : `${percent(rate.mean)}`,
      shape: (y, at) => (
        <>
          <line
            className="exp-track"
            x1={PLOT_LEFT}
            x2={PLOT_RIGHT}
            y1={y}
            y2={y}
          />
          {rate.min !== null && rate.max !== null && (
            <line
              className="exp-range"
              x1={at(rate.min)}
              x2={at(rate.max)}
              y1={y}
              y2={y}
            />
          )}
          <Mark x={at(rate.mean!)} y={y} baseline={row.baseline} />
        </>
      ),
    }
  })
  return (
    <>
      {lines.length ? (
        <RowsChart
          title="Pass rate for each config"
          summary={`Higher is better. The dot is the average. The line is the lowest to highest repeat. ${summarize(lines)}.`}
          axis={{
            from: axis[0],
            to: axis[1],
            ticks: ticks(axis, axis[1] - axis[0] > 0.5 ? 0.2 : 0.1),
            format: percent,
            label:
              'Pass rate (higher is better). The axis does not start at 0.',
          }}
          lines={lines}
        />
      ) : (
        <p className="no-data">No pass rates were measured.</p>
      )}
      <Missing
        names={rows
          .filter((row) => row.result?.pass_rate?.mean == null)
          .map((row) => row.name)}
        what="the pass rate"
      />
    </>
  )
}

export function CostChart({ rows }: { rows: ChartRow[] }) {
  const measured = rows.filter(
    (row) => row.result?.cost_per_100_conversations_usd != null,
  )
  const top = Math.max(
    0,
    ...measured.map((row) => row.result!.cost_per_100_conversations_usd!),
  )
  const scale = barAxis(top)
  const lines: Line[] = measured.map((row) => {
    const cost = row.result!.cost_per_100_conversations_usd!
    return {
      row,
      text: dollars(cost),
      shape: (y, at) => (
        <rect
          className="exp-bar"
          x={PLOT_LEFT}
          y={y - 8}
          width={Math.max(0, at(cost) - PLOT_LEFT)}
          height={16}
        />
      ),
    }
  })
  return (
    <>
      {lines.length ? (
        <RowsChart
          title="Cost per 100 conversations for each config"
          summary={`Lower is cheaper. ${summarize(lines)}.`}
          axis={{
            from: 0,
            to: scale.max,
            ticks: ticks([0, scale.max], scale.step),
            format: (value) => `$${value}`,
            label:
              'Cost per 100 conversations in US dollars (lower is cheaper)',
          }}
          lines={lines}
        />
      ) : (
        <p className="no-data">No costs were measured.</p>
      )}
      <Missing
        names={rows
          .filter((row) => row.result?.cost_per_100_conversations_usd == null)
          .map((row) => row.name)}
        what="the cost"
      />
    </>
  )
}

export function SpeedChart({ rows }: { rows: ChartRow[] }) {
  const measured = rows.filter((row) => row.result?.latency_s?.p50 != null)
  const top = Math.max(
    0,
    ...measured.map(
      (row) => row.result!.latency_s!.p95 ?? row.result!.latency_s!.p50!,
    ),
  )
  const scale = barAxis(top)
  const lines: Line[] = measured.map((row) => {
    const latency = row.result!.latency_s!
    return {
      row,
      text:
        latency.p95 === null
          ? `typical ${seconds(latency.p50)}, slow replies not measured`
          : `typical ${seconds(latency.p50)}, slow ${seconds(latency.p95)}`,
      shape: (y, at) => (
        <>
          <rect
            className="exp-bar"
            x={PLOT_LEFT}
            y={y - 8}
            width={Math.max(0, at(latency.p50!) - PLOT_LEFT)}
            height={16}
          />
          {latency.p95 !== null && (
            <>
              <line
                className="exp-range"
                x1={at(latency.p50!)}
                x2={at(latency.p95)}
                y1={y}
                y2={y}
              />
              <line
                className="exp-range"
                x1={at(latency.p95)}
                x2={at(latency.p95)}
                y1={y - 7}
                y2={y + 7}
              />
            </>
          )}
        </>
      ),
    }
  })
  return (
    <>
      {lines.length ? (
        <RowsChart
          title="Response time for each config"
          summary={`Lower is faster. The bar is the typical response (p50). The line reaches the slow responses (p95). ${summarize(lines)}.`}
          axis={{
            from: 0,
            to: scale.max,
            ticks: ticks([0, scale.max], scale.step),
            format: (value) => `${value} s`,
            label: 'Seconds per reply (lower is faster)',
          }}
          lines={lines}
        />
      ) : (
        <p className="no-data">No response times were measured.</p>
      )}
      <Missing
        names={rows
          .filter((row) => row.result?.latency_s?.p50 == null)
          .map((row) => row.name)}
        what="the response time"
      />
    </>
  )
}

const PLOT = { left: 64, right: 690, top: 28, bottom: 292 }

// Quality against cost. The size of each circle shows how slow the config is.
export function TradeoffChart({ rows }: { rows: ChartRow[] }) {
  const id = useId()
  const points = rows.filter(
    (row) =>
      row.result?.pass_rate?.mean != null &&
      row.result.cost_per_100_conversations_usd != null,
  )
  if (!points.length)
    return (
      <p className="no-data">
        No config has both a pass rate and a cost, so there is nothing to
        compare here.
      </p>
    )
  const rates = points.map((row) => row.result!.pass_rate!.mean!)
  const costs = points.map((row) => row.result!.cost_per_100_conversations_usd!)
  const axis = rateAxis(rates)
  const scale = barAxis(Math.max(...costs))
  const times = points
    .map((row) => row.result!.latency_s?.p50)
    .filter((item): item is number => typeof item === 'number')
  const slow = Math.max(...times, 0)
  const fast = Math.min(...times, slow)
  const size = (time: number | null | undefined) =>
    typeof time !== 'number'
      ? 10
      : slow === fast
        ? 12
        : 10 + 8 * ((time - fast) / (slow - fast))
  const x = (value: number) =>
    scaleTo(value, [0, scale.max], [PLOT.left, PLOT.right])
  const y = (value: number) => scaleTo(value, axis, [PLOT.bottom, PLOT.top])
  const summary = points
    .map(
      (row) =>
        `${row.number}, ${row.name}: pass rate ${percent(row.result!.pass_rate!.mean)}, cost ${dollars(row.result!.cost_per_100_conversations_usd)} per 100 conversations, typical response ${seconds(row.result!.latency_s?.p50 ?? null)}`,
    )
    .join('. ')
  return (
    <>
      <svg
        className="exp-svg"
        role="img"
        viewBox={`0 0 ${WIDTH} ${PLOT.bottom + 52}`}
        aria-labelledby={`${id}-title ${id}-summary`}
      >
        <title id={`${id}-title`}>Pass rate against cost</title>
        <desc id={`${id}-summary`}>
          Up is better quality. Left is cheaper. A bigger circle is slower.{' '}
          {summary}.
        </desc>
        <text className="exp-axis-title" x={PLOT.left} y={14}>
          Pass rate (higher is better)
        </text>
        {ticks(axis, axis[1] - axis[0] > 0.5 ? 0.2 : 0.1).map((tick) => (
          <g key={tick}>
            <line
              className="exp-grid"
              x1={PLOT.left}
              x2={PLOT.right}
              y1={y(tick)}
              y2={y(tick)}
            />
            <text
              className="exp-tick"
              x={PLOT.left - 8}
              y={y(tick) + 4}
              textAnchor="end"
            >
              {percent(tick)}
            </text>
          </g>
        ))}
        {ticks([0, scale.max], scale.step).map((tick) => (
          <g key={tick}>
            <line
              className="exp-grid"
              x1={x(tick)}
              x2={x(tick)}
              y1={PLOT.top}
              y2={PLOT.bottom}
            />
            <text
              className="exp-tick"
              x={x(tick)}
              y={PLOT.bottom + 16}
              textAnchor="middle"
            >
              {`$${tick}`}
            </text>
          </g>
        ))}
        <text
          className="exp-axis-title"
          x={(PLOT.left + PLOT.right) / 2}
          y={PLOT.bottom + 40}
          textAnchor="middle"
        >
          Cost per 100 conversations in US dollars (lower is cheaper)
        </text>
        {points.map((row) => {
          const radius = size(row.result!.latency_s?.p50)
          const cx = x(row.result!.cost_per_100_conversations_usd!)
          const cy = y(row.result!.pass_rate!.mean!)
          return (
            <g key={row.id} className={`exp-tone-${row.tone}`}>
              {row.baseline ? (
                <path
                  className="exp-point"
                  d={`M${cx} ${cy - radius - 3}L${cx + radius + 3} ${cy}L${cx} ${cy + radius + 3}L${cx - radius - 3} ${cy}Z`}
                />
              ) : (
                <circle className="exp-point" cx={cx} cy={cy} r={radius} />
              )}
              <text
                className="exp-point-number"
                x={cx}
                y={cy + 4}
                textAnchor="middle"
              >
                {row.number}
              </text>
            </g>
          )
        })}
      </svg>
      <ol className="exp-legend" aria-label="Chart key">
        {points.map((row) => (
          <li key={row.id}>
            <span className={`exp-legend-number exp-tone-${row.tone}`}>
              <span>{row.number}</span>
            </span>
            <span>
              <strong>{row.name}</strong>
              {' \u2014 '}
              {row.verdict}. Pass rate {percent(row.result!.pass_rate!.mean)},{' '}
              {dollars(row.result!.cost_per_100_conversations_usd)} per 100,
              typical response {seconds(row.result!.latency_s?.p50 ?? null)}.
            </span>
          </li>
        ))}
      </ol>
      <Missing
        names={rows
          .filter((row) => !points.includes(row))
          .map((row) => row.name)}
        what="the pass rate or the cost"
      />
    </>
  )
}
