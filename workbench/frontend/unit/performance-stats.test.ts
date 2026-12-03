import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  NOT_REPORTED_MODEL,
  formatMeasurementModel,
  hasModelAttribution,
  percentile,
  reportedModelsFromObservation,
  summarizeByModel,
  type Measurement,
} from '../src/performance-stats.ts'

const makeMeasurement = (
  overrides: Partial<Measurement> & Pick<Measurement, 'id' | 'duration'>,
): Measurement => ({
  agent: 'Support handoff helper',
  agentId: 'library-support-handoff',
  outcome: 'completed',
  at: 1_700_000_000_000,
  ...overrides,
})

describe('performance stats', () => {
  it('uses nearest-rank percentiles', () => {
    assert.equal(percentile([], 0.5), null)
    assert.equal(percentile([30, 10, 20], 0.5), 20)
    assert.equal(percentile([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 0.9), 9)
    assert.equal(percentile([5], 0.9), 5)
  })

  it('extracts unique non-null reported models in first-seen order', () => {
    assert.deepEqual(reportedModelsFromObservation(null), [])
    assert.deepEqual(
      reportedModelsFromObservation({
        deployment: 'model-router',
        calls: [
          {
            reported_model: 'gpt-6-luna',
            model_status: 'reported',
            usage: null,
          },
          { reported_model: null, model_status: 'not_reported', usage: null },
          {
            reported_model: 'DeepSeek-V4.1-Flash',
            model_status: 'reported',
            usage: null,
          },
          {
            reported_model: 'gpt-6-luna',
            model_status: 'reported',
            usage: null,
          },
          { reported_model: null, model_status: 'invalid', usage: null },
        ],
      }),
      ['gpt-6-luna', 'DeepSeek-V4.1-Flash'],
    )
  })

  it('formats deployment and routed model labels cleanly', () => {
    assert.equal(
      formatMeasurementModel({
        deployment: 'model-router',
        reportedModels: ['gpt-6-luna'],
      }),
      'model-router → gpt-6-luna',
    )
    assert.equal(
      formatMeasurementModel({
        deployment: 'model-router',
        reportedModels: ['gpt-6-luna', 'DeepSeek-V4.1-Flash', 'gpt-6-luna'],
      }),
      'model-router → gpt-6-luna, DeepSeek-V4.1-Flash',
    )
    assert.equal(
      formatMeasurementModel({
        deployment: 'gpt-4.1',
        reportedModels: ['gpt-4.1'],
      }),
      'gpt-4.1',
    )
    assert.equal(
      formatMeasurementModel({
        deployment: 'model-router',
        reportedModels: [],
      }),
      'model-router',
    )
    assert.equal(
      formatMeasurementModel({
        deployment: null,
        reportedModels: ['mai-code-2-flash'],
      }),
      'mai-code-2-flash',
    )
    assert.equal(formatMeasurementModel({}), '—')
    assert.equal(hasModelAttribution({}), false)
    assert.equal(hasModelAttribution({ deployment: 'model-router' }), true)
  })

  it('summarizes completed attributed requests by deployment and underlying model', () => {
    const rows = summarizeByModel([
      makeMeasurement({
        id: '1',
        duration: 1000,
        deployment: 'model-router',
        reportedModels: ['gpt-6-luna'],
        usage: {
          input_tokens: 400,
          output_tokens: 100,
          total_tokens: 500,
          cached_tokens: 0,
          reasoning_tokens: 0,
        },
      }),
      makeMeasurement({
        id: '2',
        duration: 3000,
        deployment: 'model-router',
        reportedModels: ['gpt-6-luna'],
        usage: {
          input_tokens: 600,
          output_tokens: 200,
          total_tokens: 800,
          cached_tokens: 0,
          reasoning_tokens: 0,
        },
      }),
      makeMeasurement({
        id: '3',
        duration: 1500,
        deployment: 'model-router',
        reportedModels: ['gpt-6-luna', 'DeepSeek-V4.1-Flash'],
        usage: null,
      }),
      makeMeasurement({
        id: '4',
        duration: 900,
        deployment: 'gpt-4.1',
        reportedModels: ['gpt-4.1'],
        usage: {
          input_tokens: 500,
          output_tokens: 150,
          total_tokens: 650,
          cached_tokens: 0,
          reasoning_tokens: 0,
        },
      }),
      makeMeasurement({
        id: '5',
        duration: 1200,
        deployment: 'model-router',
        reportedModels: [],
        usage: {
          input_tokens: 100,
          output_tokens: null,
          total_tokens: 120,
          cached_tokens: null,
          reasoning_tokens: null,
        },
      }),
      // Excluded: non-completed and unattributed hosted measurements.
      makeMeasurement({
        id: '6',
        outcome: 'failed',
        duration: 5000,
        deployment: 'model-router',
        reportedModels: ['gpt-6-luna'],
      }),
      makeMeasurement({
        id: '7',
        agentId: 'hosted-agent',
        duration: 800,
      }),
    ])

    assert.equal(rows.length, 4)

    // Sorted by count desc, then deployment asc, then reportedModel asc.
    assert.deepEqual(rows[0], {
      key: 'model-router::gpt-6-luna',
      deployment: 'model-router',
      reportedModel: 'gpt-6-luna',
      count: 2,
      share: 40,
      averageMs: 2000,
      p90Ms: 3000,
      inputTokens: 1000,
      outputTokens: 300,
      totalTokens: 1300,
      missingUsageCount: 0,
    })

    assert.deepEqual(rows[1], {
      key: 'gpt-4.1::gpt-4.1',
      deployment: 'gpt-4.1',
      reportedModel: 'gpt-4.1',
      count: 1,
      share: 20,
      averageMs: 900,
      p90Ms: 900,
      inputTokens: 500,
      outputTokens: 150,
      totalTokens: 650,
      missingUsageCount: 0,
    })

    assert.deepEqual(rows[2], {
      key: 'model-router::gpt-6-luna, DeepSeek-V4.1-Flash',
      deployment: 'model-router',
      reportedModel: 'gpt-6-luna, DeepSeek-V4.1-Flash',
      count: 1,
      share: 20,
      averageMs: 1500,
      p90Ms: 1500,
      inputTokens: null,
      outputTokens: null,
      totalTokens: null,
      missingUsageCount: 1,
    })

    assert.deepEqual(rows[3], {
      key: `model-router::${NOT_REPORTED_MODEL}`,
      deployment: 'model-router',
      reportedModel: NOT_REPORTED_MODEL,
      count: 1,
      share: 20,
      averageMs: 1200,
      p90Ms: 1200,
      inputTokens: null,
      outputTokens: null,
      totalTokens: null,
      missingUsageCount: 1,
    })
  })

  it('returns an empty summary when no completed requests report a model', () => {
    assert.deepEqual(
      summarizeByModel([
        makeMeasurement({ id: '1', duration: 700 }),
        makeMeasurement({
          id: '2',
          outcome: 'timed-out',
          duration: 15000,
          deployment: 'model-router',
          reportedModels: ['gpt-6-luna'],
        }),
      ]),
      [],
    )
  })
})
