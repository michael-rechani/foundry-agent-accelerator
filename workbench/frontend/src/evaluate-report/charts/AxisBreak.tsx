// The zigzag at the foot of a vertical axis that doesn't start at zero. The note under the chart says the same in words.
export function AxisBreak({ x, floor }: { x: number; floor: number }) {
  return (
    <path
      className="ev-lc-break"
      d={`M${x} ${floor - 16} v4 l-4 2 l8 4 l-4 2 v4`}
      aria-hidden="true"
    />
  )
}
