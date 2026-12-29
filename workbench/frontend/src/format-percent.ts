// The one rounding rule for pass rates: a percentage with one decimal, rounded half up, with a
// trailing .0 dropped (0.875 -> "87.5%", 1 -> "100%"). scoring_contract.format_percent in the
// backend uses the same rule, so the Lab, Trends, Markdown and CLI show the same number.
export const formatPercent = (fraction: number) => {
  const value = Number((fraction * 100).toFixed(6))
  return `${Math.floor(value * 10 + 0.5 + 1e-9) / 10}%`
}
