import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  cacheHitRate,
  estimateCost,
  formatCompactTokens,
  formatEstimatedCost,
  parseRates,
  parseUsage,
  totalUsage,
  usageDetail,
  usageLabel,
} from '../src/token-usage.ts'

const reported = {
  input_tokens: 1200,
  output_tokens: 300,
  total_tokens: 1500,
  cached_tokens: 200,
  reasoning_tokens: 120,
}

describe('token usage', () => {
  it('keeps only non-negative integer counts and treats all-missing as unreported', () => {
    assert.deepEqual(parseUsage(reported), reported)
    assert.equal(parseUsage(null), null)
    assert.equal(parseUsage({ total_tokens: -1, input_tokens: 'x' }), null)
    assert.deepEqual(parseUsage({ total_tokens: 7, input_tokens: 1.5 }), {
      input_tokens: null,
      output_tokens: null,
      total_tokens: 7,
      cached_tokens: null,
      reasoning_tokens: null,
    })
  })

  it('labels missing usage as not reported, never zero', () => {
    assert.equal(usageLabel(undefined), null)
    assert.equal(usageLabel(null), 'Token total not reported')
    assert.equal(
      usageLabel({ ...reported, total_tokens: null }),
      'Token total not reported',
    )
    assert.equal(usageLabel(reported), '1,500 tokens')
    assert.equal(
      usageDetail(reported),
      '1,200 in (200 cached) · 300 out (120 reasoning) · 1,500 total',
    )
    assert.equal(
      usageDetail({ ...reported, output_tokens: null, reasoning_tokens: null }),
      '1,200 in (200 cached) · out not reported · 1,500 total',
    )
  })

  it('totals reported replies and counts the rest as missing', () => {
    assert.deepEqual(
      totalUsage([
        reported,
        null,
        { ...reported, output_tokens: null },
        reported,
      ]),
      {
        input: 2400,
        output: 600,
        total: 3000,
        cached: 400,
        reasoning: 240,
        measured: 2,
        missing: 2,
      },
    )
  })

  it('formats compact token counts and calculates cache hit rate', () => {
    assert.equal(formatCompactTokens(0), '0')
    assert.equal(formatCompactTokens(850), '850')
    assert.equal(formatCompactTokens(1_000), '1k')
    assert.equal(formatCompactTokens(12_400), '12.4k')
    assert.equal(formatCompactTokens(125_400), '125k')
    assert.equal(formatCompactTokens(999_950), '1M')
    assert.equal(formatCompactTokens(1_250_000), '1.3M')

    assert.equal(cacheHitRate({ input: 0, cached: 0 }), null)
    assert.equal(cacheHitRate({ input: 1000, cached: 0 }), null)
    assert.equal(cacheHitRate({ input: 1000, cached: 620 }), 0.62)
    assert.equal(cacheHitRate({ input: 500, cached: 800 }), 1)
  })

  it('estimates from user rates per million tokens including optional cached input rate', () => {
    assert.equal(
      estimateCost(
        { input: 2_000_000, output: 500_000 },
        { input: 2, output: 8 },
      ),
      8,
    )
    // Without cachedInput, cached tokens remain priced at full input rate.
    assert.equal(
      estimateCost(
        { input: 2_000_000, cached: 1_000_000, output: 500_000 },
        { input: 2, output: 8 },
      ),
      8,
    )
    // With cachedInput, cached portion uses cachedInput and uncached uses input.
    assert.equal(
      estimateCost(
        { input: 2_000_000, cached: 1_000_000, output: 500_000 },
        { input: 2, output: 8, cachedInput: 0.5 },
      ),
      6.5,
    )
    assert.deepEqual(parseRates({ input: 0, output: 1.5 }), {
      input: 0,
      output: 1.5,
    })
    assert.deepEqual(parseRates({ input: 2, output: 8, cachedInput: 0.5 }), {
      input: 2,
      output: 8,
      cachedInput: 0.5,
    })
    for (const bad of [
      null,
      { input: -1, output: 1 },
      { input: 1 },
      { input: NaN, output: 1 },
      { input: 2, output: 8, cachedInput: -0.1 },
      { input: 2, output: 8, cachedInput: 'free' },
    ])
      assert.equal(parseRates(bad), null)
  })

  it('distinguishes a small positive estimate from zero', () => {
    const small = estimateCost(
      { input: 10, output: 10 },
      { input: 0.4, output: 1.6 },
    )
    assert.equal(formatEstimatedCost(small), '<0.0001')
    assert.equal(formatEstimatedCost(0), '0')
    assert.equal(formatEstimatedCost(0.0001), '0.0001')
    assert.equal(formatEstimatedCost(1234.5), '1,234.5')
  })
})
