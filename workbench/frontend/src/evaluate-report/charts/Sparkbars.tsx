import type { ChartTone } from './geometry'

export type SparkbarsProps = {
  // What the bars count, for example "Runs per slice of the range".
  label: string
  // One count per bar, oldest first.
  values: number[]
  tone?: ChartTone
}

const WIDTH = 104
const HEIGHT = 32
const GAP = 3

// A row of small bars, one per slice of time. It draws nothing when no bar has anything in it.
export function Sparkbars({ label, values, tone = 'blue' }: SparkbarsProps) {
  const max = Math.max(0, ...values)
  if (!(max > 0)) return null
  const width = (WIDTH - GAP * (values.length - 1)) / values.length
  return (
    <svg
      className={`ev-spark ev-sparkbars ev-tone-${tone}`}
      viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
      role="img"
      aria-label={`${label}: ${values.join(', ')}.`}
    >
      {values.map((value, index) => {
        const height = value === 0 ? 1.5 : Math.max(3, (value / max) * HEIGHT)
        return (
          <rect
            key={index}
            className={
              value === 0 ? 'ev-sparkbar ev-sparkbar-empty' : 'ev-sparkbar'
            }
            x={index * (width + GAP)}
            y={HEIGHT - height}
            width={width}
            height={height}
            rx="1.5"
          />
        )
      })}
    </svg>
  )
}
