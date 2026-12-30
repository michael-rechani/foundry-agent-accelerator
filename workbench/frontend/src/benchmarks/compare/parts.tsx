// Small pieces the Compare views share.
import {
  ArrowDown,
  ArrowUp,
  CircleCheck,
  CircleHelp,
  Equal,
  TriangleAlert,
} from 'lucide-react'
import type { Verdict } from '../../experiments'
import { changeLabels, type ChangeKind } from './compare-tests'

const verdictIcons: Record<Verdict, typeof CircleCheck> = {
  ok: Equal,
  improvement: CircleCheck,
  regression: TriangleAlert,
  inconclusive: CircleHelp,
}

export function VerdictBadge({
  verdict,
  label,
}: {
  verdict: Verdict
  label: string
}) {
  const Icon = verdictIcons[verdict]
  return (
    <span className={`cmp-verdict cmp-verdict-${verdict}`}>
      <Icon size={15} aria-hidden="true" />
      {label}
    </span>
  )
}

const changeIcons: Record<ChangeKind, typeof CircleCheck> = {
  worse: ArrowDown,
  better: ArrowUp,
  unchanged: Equal,
  unclear: CircleHelp,
}

export function ChangeBadge({ change }: { change: ChangeKind }) {
  const Icon = changeIcons[change]
  return (
    <span className={`cmp-change cmp-change-${change}`}>
      <Icon size={14} aria-hidden="true" />
      {changeLabels[change]}
    </span>
  )
}

export type Tone = 'baseline' | 'compared' | 'other'

// One bar on a scale that starts at zero. The number is always written next to it.
export function Bar({
  value,
  max,
  tone,
  range,
}: {
  value: number | null
  max: number
  tone: Tone
  range?: { low: number; high: number } | null
}) {
  if (value === null || !(max > 0)) return null
  const at = (part: number) =>
    `${Math.min(100, Math.max(0, (part / max) * 100))}%`
  return (
    <svg
      className={`cmp-bar cmp-tone-${tone}`}
      width="100%"
      height="10"
      aria-hidden="true"
    >
      <rect className="cmp-bar-track" y="2" width="100%" height="6" rx="3" />
      <rect
        className="cmp-bar-fill"
        y="2"
        width={at(value)}
        height="6"
        rx="3"
      />
      {range && (
        <g className="cmp-bar-range">
          <line x1={at(range.low)} x2={at(range.high)} y1="5" y2="5" />
          <line x1={at(range.low)} x2={at(range.low)} y1="1" y2="9" />
          <line x1={at(range.high)} x2={at(range.high)} y1="1" y2="9" />
        </g>
      )}
    </svg>
  )
}

export function RunTag({ tone, children }: { tone: Tone; children: string }) {
  return <span className={`cmp-tag cmp-tone-${tone}`}>{children}</span>
}
