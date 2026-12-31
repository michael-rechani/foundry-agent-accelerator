import {
  benchmarkFloor,
  countLabel,
  estimateFor,
  MAX_REPEATS,
  sumEstimates,
  type EvaluateStatus,
  type TestSet,
} from '../evaluate.ts'

// Keep sub-cent differences visible, including on caps above $10. Decisions use unrounded amounts.
export const planUsd = (amount: number) =>
  Number(amount.toPrecision(12)).toLocaleString('en-US', {
    style: 'currency',
    currency: 'USD',
    maximumFractionDigits: 12,
  })

type Target = { id: string; set: TestSet }
export type Choice = { targets: string[]; repeats: number; usd: number }
export type Advice = {
  compatible: boolean
  plan: string
  evidence: string
  minimum?: string
  choice?: Choice
  suite?: Choice & { cases: number }
  unavailable?: string
}

export function benchmarkAdvice(
  status: EvaluateStatus,
  targets: Target[],
  baseline: string,
  cases: number,
  repeats: number,
  qualityPerAnswer: number | null,
): Advice {
  const first = targets[0].set
  const distinct = first.distinctCaseCount ?? cases
  const compatible = targets.every(
    ({ set }) =>
      set.id === first.id &&
      set.caseCount === first.caseCount &&
      set.fingerprint === first.fingerprint,
  )
  const minimum = status.verdictMinimum
  const plan = `${countLabel(distinct, 'distinct case')} × ${countLabel(repeats, 'repeat')} per target`
  if (!compatible)
    return {
      compatible,
      plan: 'Different Standard checks',
      evidence: 'Choose targets with the same checks or use one saved suite.',
    }
  if (!minimum)
    return {
      compatible,
      plan,
      evidence:
        'Numeric verdict requirements unavailable. Refresh the Lab to check.',
    }

  const needCases = distinct < minimum.cases
  const needRepeats = repeats < minimum.repeats
  const canSizeSuite = status.maxSuiteCases
    ? minimum.cases <= status.maxSuiteCases
    : !!first.own
  const need = [
    needCases &&
      (canSizeSuite
        ? `choose a suite with at least ${minimum.cases} distinct cases`
        : `choose a test set with at least ${minimum.cases} distinct cases`),
    needRepeats &&
      (minimum.repeats > MAX_REPEATS
        ? `the required ${minimum.repeats} repeats exceed the Lab limit of ${MAX_REPEATS}`
        : `set at least ${minimum.repeats} repeats`),
  ].filter(Boolean)
  const evidence = need.length
    ? `Exploratory only: ${need.join('; ')}.`
    : targets.length > 1
      ? 'Eligible for a numeric verdict. Results may still be inconclusive.'
      : 'Eligible for a numeric verdict with a matching Benchmark. Results may still be inconclusive.'
  const advice = {
    compatible,
    plan,
    evidence,
    minimum: `Minimum: ${countLabel(minimum.cases, 'paired case')} × ${countLabel(minimum.repeats, 'repeat')}.`,
  }

  const cap = status.perRunCapUsd
  const turns = status.remainingTurns
  if (
    cap === null ||
    qualityPerAnswer === null ||
    minimum.repeats > MAX_REPEATS
  )
    return advice
  const price = (group: Target[], count: number, times: number) => {
    const usd = sumEstimates(
      group.map(({ set }) =>
        estimateFor(
          set.own || cases === count ? set : { ...set, caseCount: count },
          count,
          times,
        ),
      ),
    ).usdAtMost
    return usd === null ? null : usd + qualityPerAnswer * (count * times)
  }
  const fits = (usd: number, answers: number) =>
    usd <= cap && (turns === null || answers <= turns)
  const current = price(targets, cases, repeats)
  if (current === null) return advice
  if (fits(current, cases * repeats * targets.length) && !need.length)
    return advice

  // Keep the whole selection if possible. Otherwise keep both the primary and the baseline.
  const groups = [targets]
  if (targets.length > 2)
    for (const other of targets.slice(1))
      if (baseline === targets[0].id || baseline === other.id)
        groups.push([targets[0], other])
  const times = Math.max(benchmarkFloor(status), minimum.repeats)
  const sizes = [cases]
  if (
    canSizeSuite &&
    cases !== minimum.cases &&
    targets.every(({ set }) => set.own || set.perAnswerUsdAtMost != null)
  )
    sizes.push(minimum.cases)
  for (const size of sizes) {
    if ((size === cases ? distinct : size) < minimum.cases) continue
    for (const group of groups) {
      const usd = price(group, size, times)
      if (usd === null || !fits(usd, size * times * group.length)) continue
      const ids = group.map(({ id }) => id)
      if (size !== cases)
        return {
          ...advice,
          suite: { cases: size, repeats: times, usd, targets: ids },
        }
      return { ...advice, choice: { targets: ids, repeats: times, usd } }
    }
  }
  if (needCases && !sizes.includes(minimum.cases)) return advice
  return {
    ...advice,
    unavailable: `No eligible setup fits this budget for ${targets.length > 1 ? 'these targets and baseline' : 'this target'}${canSizeSuite ? '' : ' on these checks'}. ${qualityPerAnswer ? 'Try turning off quality scores.' : 'Try a less expensive target. A smaller check is exploratory only.'}`,
  }
}
