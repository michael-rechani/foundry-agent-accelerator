import assert from 'node:assert/strict'
import { test } from 'node:test'
import { comparisonHeadline } from '../src/benchmarks/benchmark-evidence.ts'
import type { Verdict } from '../src/benchmarks/compare/compare-model.ts'

test('the comparison headline counts regressions and never names a winner', () => {
  const cases: [Verdict[], string][] = [
    [['regression', 'pass'], '1 of 2 compared runs shows a regression'],
    [['regression', 'regression'], '2 of 2 compared runs show a regression'],
    [['pass', 'pass'], 'No compared run shows a regression'],
    [['pass', 'inconclusive'], '1 of 2 compared runs has no verdict yet'],
    [['inconclusive', 'inconclusive'], 'No verdict yet for any compared run'],
    [['regression'], 'The compared run shows a regression'],
    [['pass'], 'No regression found in the compared run'],
    [['inconclusive'], 'No verdict yet for the compared run'],
  ]
  for (const [verdicts, headline] of cases)
    assert.equal(comparisonHeadline(verdicts), headline)
})
