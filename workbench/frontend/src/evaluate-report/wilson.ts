// The Wilson score interval for a pass rate: k passed out of n scored answers.
// It stays inside 0–100% and is honest for small samples, where a plain ±
// interval is not. 95% by default.

// Below this many scored answers, a pass rate is a first look, whatever a report's own minimum says.
export const MIN_SCORED_ANSWERS = 20

export type Interval = { low: number; high: number }

export const Z95 = 1.959964

export function wilson(
  passed: number,
  scored: number,
  z = Z95,
): Interval | null {
  if (
    !Number.isInteger(passed) ||
    !Number.isInteger(scored) ||
    scored <= 0 ||
    passed < 0 ||
    passed > scored
  )
    return null
  const p = passed / scored
  const z2 = z * z
  const center = (p + z2 / (2 * scored)) / (1 + z2 / scored)
  const margin =
    (z / (1 + z2 / scored)) *
    Math.sqrt((p * (1 - p)) / scored + z2 / (4 * scored * scored))
  return {
    low: Math.max(0, center - margin),
    high: Math.min(1, center + margin),
  }
}

export const overlaps = (a: Interval, b: Interval) =>
  a.low <= b.high && b.low <= a.high
