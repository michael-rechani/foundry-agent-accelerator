// The numbers behind the visual summary above the cases list. Only values the
// report holds; a value it does not hold stays null so the page can say so.
// Uses erasable TypeScript only so `node --test` can import it directly.
import { INFRASTRUCTURE, type ExperimentResult } from '../experiments.ts'
import { isBlockedReason, isError } from './report-model.ts'

export type RunBreakdown = {
  passed: number
  failed: number
  blocked: number
  // Questions that got no answer because of a timeout, an incomplete reply or an
  // unreachable agent. They are left out of the pass rate.
  errored: number
  total: number
}

const ERRORS = INFRASTRUCTURE

// Every question asked in every run, split into passed, did not pass, blocked and
// errored. Blocked runs count as not passed in the pass rate but are kept apart here.
// Uses the report's outcome counts when it has them; older reports are read from
// their failed cases.
export function runBreakdown(
  result: ExperimentResult | null,
): RunBreakdown | null {
  if (!result) return null
  const counts = result.outcome_counts
  if (counts) {
    const errored = ERRORS.reduce((sum, name) => sum + counts[name], 0)
    const total = Object.values(counts).reduce((sum, value) => sum + value, 0)
    if (total <= 0) return null
    return {
      passed: counts.passed,
      failed: counts.failed_check + counts.unanswered,
      blocked: counts.blocked_content_filter,
      errored,
      total,
    }
  }
  let blocked = 0
  let failed = 0
  let errored = 0
  for (const item of result.failed_cases) {
    if (isError(item)) errored++
    else if (isBlockedReason(item.reason)) blocked++
    else failed++
  }
  const asked = result.case_count * Math.max(1, result.repeats)
  const total = Math.max(asked, failed + blocked + errored)
  if (total <= 0) return null
  return {
    passed: total - failed - blocked - errored,
    failed,
    blocked,
    errored,
    total,
  }
}

// The number of questions asked, but only when the report itself shows that all of
// them passed: cases were run, the measured pass rate is 100% with nothing lower
// anywhere, and no case is listed as not passed. Anything less returns null.
export function allPassedTotal(result: ExperimentResult | null): number | null {
  if (!result || result.case_count <= 0 || result.repeats <= 0) return null
  if (result.failed_cases.length > 0) return null
  const rate = result.pass_rate
  if (!rate || rate.mean !== 1) return null
  if (rate.min !== null && rate.min !== 1) return null
  if (rate.max !== null && rate.max !== 1) return null
  if (rate.per_repeat?.some((value) => value !== null && value !== 1))
    return null
  if (Object.values(result.category_pass_rates).some((value) => value !== 1))
    return null
  return result.case_count * result.repeats
}
