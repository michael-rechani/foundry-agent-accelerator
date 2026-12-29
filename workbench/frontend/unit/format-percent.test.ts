import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { describe, it } from 'node:test'
import { formatPercent } from '../src/format-percent.ts'

// Cases shared with the backend's scoring_contract.format_percent, so both sides round alike.
const cases = JSON.parse(
  readFileSync(
    new URL('../../tests/percent_cases.json', import.meta.url),
    'utf8',
  ),
) as [number, string][]

describe('formatPercent', () => {
  it('shows one decimal, rounds half up and drops a trailing .0', () => {
    for (const [fraction, shown] of cases)
      assert.equal(formatPercent(fraction), shown, String(fraction))
  })
})
