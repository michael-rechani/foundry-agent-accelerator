export type Usage = {
  input_tokens: number | null
  output_tokens: number | null
  total_tokens: number | null
  cached_tokens: number | null
  reasoning_tokens: number | null
}

// Prices per one million tokens that the user types in; never shipped with the Lab.
export type Rates = { input: number; output: number; cachedInput?: number }

const fields = [
  'input_tokens',
  'output_tokens',
  'total_tokens',
  'cached_tokens',
  'reasoning_tokens',
] as const

const count = (value: unknown) =>
  typeof value === 'number' && Number.isSafeInteger(value) && value >= 0
    ? value
    : null

/** Returns reported token counts, or null when the reply reported none. */
export function parseUsage(value: unknown): Usage | null {
  if (!value || typeof value !== 'object') return null
  const source = value as Record<string, unknown>
  const usage = Object.fromEntries(
    fields.map((field) => [field, count(source[field])]),
  ) as Usage
  return fields.some((field) => usage[field] !== null) ? usage : null
}

export const formatTokens = (value: number) => value.toLocaleString('en-US')

export function formatCompactTokens(value: number) {
  const n = Math.max(0, value)
  if (n < 1_000) return String(Math.round(n))
  if (n < 999_950) {
    const k = n / 1_000
    return `${k >= 100 ? Math.round(k) : k.toFixed(1).replace(/\.0$/, '')}k`
  }
  const m = n / 1_000_000
  return `${m >= 100 ? Math.round(m) : m.toFixed(1).replace(/\.0$/, '')}M`
}

export function cacheHitRate(totals: { input: number; cached?: number }) {
  const cached = totals.cached ?? 0
  if (totals.input <= 0 || cached <= 0) return null
  return Math.min(1, cached / totals.input)
}

export function usageLabel(usage: Usage | null | undefined) {
  if (usage === undefined) return null
  return usage?.total_tokens != null
    ? `${formatTokens(usage.total_tokens)} tokens`
    : 'Token total not reported'
}

export function usageDetail(usage: Usage) {
  const part = (value: number | null, label: string, extra?: string) =>
    value === null
      ? `${label} not reported`
      : `${formatTokens(value)} ${label}${extra ?? ''}`
  return [
    part(
      usage.input_tokens,
      'in',
      usage.cached_tokens
        ? ` (${formatTokens(usage.cached_tokens)} cached)`
        : '',
    ),
    part(
      usage.output_tokens,
      'out',
      usage.reasoning_tokens
        ? ` (${formatTokens(usage.reasoning_tokens)} reasoning)`
        : '',
    ),
    part(usage.total_tokens, 'total'),
  ].join(' · ')
}

/** Sums reported tokens. Replies without a count are tallied, not treated as zero. */
export function totalUsage(items: (Usage | null)[]) {
  let input = 0
  let output = 0
  let total = 0
  let cached = 0
  let reasoning = 0
  let missing = 0
  for (const usage of items) {
    if (
      usage?.input_tokens == null ||
      usage.output_tokens == null ||
      usage.total_tokens == null
    ) {
      missing += 1
      continue
    }
    input += usage.input_tokens
    output += usage.output_tokens
    total += usage.total_tokens
    cached += usage.cached_tokens ?? 0
    reasoning += usage.reasoning_tokens ?? 0
  }
  return {
    input,
    output,
    total,
    cached,
    reasoning,
    measured: items.length - missing,
    missing,
  }
}

/** Estimate at the user's rates. Uses optional cachedInput rate when configured; otherwise prices cached input at the full input rate. */
export function estimateCost(
  totals: { input: number; output: number; cached?: number },
  rates: Rates,
) {
  if (rates.cachedInput != null && (totals.cached ?? 0) > 0) {
    const cached = Math.min(totals.input, Math.max(0, totals.cached ?? 0))
    const uncached = Math.max(0, totals.input - cached)
    return (
      (uncached * rates.input +
        cached * rates.cachedInput +
        totals.output * rates.output) /
      1_000_000
    )
  }
  return (totals.input * rates.input + totals.output * rates.output) / 1_000_000
}

export function formatEstimatedCost(cost: number) {
  return cost > 0 && cost < 0.0001
    ? '<0.0001'
    : cost.toLocaleString('en-US', { maximumFractionDigits: 4 })
}

export function parseRates(value: unknown): Rates | null {
  if (!value || typeof value !== 'object') return null
  const { input, output, cachedInput } = value as Record<string, unknown>
  const valid = (rate: unknown) =>
    typeof rate === 'number' && Number.isFinite(rate) && rate >= 0 && rate < 1e6
  if (!valid(input) || !valid(output)) return null
  if (cachedInput === undefined || cachedInput === null) {
    return { input: input as number, output: output as number }
  }
  if (!valid(cachedInput)) return null
  return {
    input: input as number,
    output: output as number,
    cachedInput: cachedInput as number,
  }
}

const RATES_KEY = 'foundry-lab-token-rates'
export const RATES_CHANGED_EVENT = 'foundry-lab-rates-changed'

export function loadRates(): Rates | null {
  try {
    return parseRates(JSON.parse(localStorage.getItem(RATES_KEY) ?? 'null'))
  } catch {
    return null
  }
}

export function storeRates(rates: Rates | null) {
  try {
    if (rates) localStorage.setItem(RATES_KEY, JSON.stringify(rates))
    else localStorage.removeItem(RATES_KEY)
  } catch {
    // Storage can be unavailable in private browsing; the estimate still works for this tab.
  }
  if (typeof window !== 'undefined') {
    window.dispatchEvent(new CustomEvent(RATES_CHANGED_EVENT))
  }
}

export function subscribeRates(listener: () => void) {
  if (typeof window === 'undefined') return () => {}
  const onStorage = (event: StorageEvent) => {
    if (event.key === null || event.key === RATES_KEY) listener()
  }
  window.addEventListener(RATES_CHANGED_EVENT, listener)
  window.addEventListener('storage', onStorage)
  return () => {
    window.removeEventListener(RATES_CHANGED_EVENT, listener)
    window.removeEventListener('storage', onStorage)
  }
}
