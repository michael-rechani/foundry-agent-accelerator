import type { DeltaTone } from './geometry'

export type DeltaPillProps = {
  // The change written out with its sign, for example "+8 pts" or "\u22128%".
  text: string
  // Whether the change is good or bad is up to the caller, since it depends on the measure.
  tone: DeltaTone
  // Which way the value moved. The arrow means the change is not told by colour alone.
  direction?: 'up' | 'down' | 'flat'
  // Extra words for a screen reader, for example "compared with the reference setup".
  srContext?: string
}

const arrows = {
  up: 'M4 1.5 7 6.5H1Z',
  down: 'M4 6.5 1 1.5h6Z',
  flat: 'M1 4h6',
}

// A small coloured pill with the size of a change.
export function DeltaPill({
  text,
  tone,
  direction = 'flat',
  srContext,
}: DeltaPillProps) {
  return (
    <span className={`ev-delta ev-delta-${tone}`}>
      <svg viewBox="0 0 8 8" width="8" height="8" aria-hidden="true">
        <path
          d={arrows[direction]}
          className={direction === 'flat' ? 'ev-delta-dash' : 'ev-delta-arrow'}
        />
      </svg>
      <span className="ev-mono">{text}</span>
      {srContext && <span className="visually-hidden">{` ${srContext}`}</span>}
    </span>
  )
}
