// The one rounding rule for pass rates: a percentage with one decimal, rounded half up, with a
// trailing .0 dropped (0.875 -> "87.5%", 1 -> "100%"). scoring_contract.format_percent in the
// backend uses the same rule, so the Lab, Trends, Markdown and CLI show the same number.
//
// It rounds the shortest decimal form of the number (what String() gives) digit by digit, with no
// rounding in between, so a value just below a tie (0.874499999) rounds down and one on a tie
// (0.8745) rounds up, as in the backend.
export const percentNumber = (fraction: number): string => {
  const [mantissa, exponent = '0'] = Math.abs(fraction).toString().split('e')
  const [whole, decimals = ''] = mantissa.split('.')
  let digits = whole + decimals
  // Where the decimal point sits in `digits`, after multiplying by 100.
  let point = whole.length + Number(exponent) + 2
  if (point < 1) {
    digits = '0'.repeat(1 - point) + digits
    point = 1
  }
  digits = digits.padEnd(point + 2, '0')
  const tenths =
    Number(digits.slice(0, point + 1)) + (digits[point + 1] >= '5' ? 1 : 0)
  const shown =
    tenths % 10 === 0
      ? `${tenths / 10}`
      : `${Math.floor(tenths / 10)}.${tenths % 10}`
  return fraction < 0 && tenths !== 0 ? `-${shown}` : shown
}

export const formatPercent = (fraction: number) => `${percentNumber(fraction)}%`
