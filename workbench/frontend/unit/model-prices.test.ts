import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import test from 'node:test'
import { fileURLToPath } from 'node:url'
import {
  REFERENCE_MODEL_PRICES,
  REFERENCE_PRICE_SNAPSHOT,
  VOICE_LIVE_REFERENCE_PRICES,
  isModelRouterDeployment,
  lookupReferenceModelPrice,
  summarizeReferenceCosts,
} from '../src/model-prices.ts'
import type { Measurement } from '../src/performance-stats.ts'

const here = path.dirname(fileURLToPath(import.meta.url))
const evidencePath = path.resolve(
  here,
  '..',
  '..',
  '..',
  'evaluations',
  'evidence',
  'model-prices-2026-12.json',
)

test('frontend reference catalog stays in exact parity with evaluations/evidence/model-prices-2026-12.json', () => {
  const evidence = JSON.parse(fs.readFileSync(evidencePath, 'utf8'))
  assert.equal(REFERENCE_PRICE_SNAPSHOT.currency, evidence.currency)
  assert.equal(REFERENCE_PRICE_SNAPSHOT.retrievedOn, evidence.retrieved_on)
  assert.equal(REFERENCE_PRICE_SNAPSHOT.region, evidence.region)
  assert.equal(
    REFERENCE_PRICE_SNAPSHOT.deploymentType,
    evidence.deployment_type,
  )
  assert.equal(
    REFERENCE_PRICE_SNAPSHOT.routerFeePerMillionInputUsd,
    evidence.routing_fee.per_million_input_tokens_usd,
  )

  const evidenceModels = Object.keys(evidence.models).sort()
  const frontendModels = REFERENCE_MODEL_PRICES.map(
    (entry) => entry.model,
  ).sort()
  assert.deepEqual(frontendModels, evidenceModels)

  for (const entry of REFERENCE_MODEL_PRICES) {
    const raw = evidence.models[entry.model]
    assert.equal(entry.input, raw.input, `${entry.model} input`)
    assert.equal(entry.cachedInput, raw.cached_input, `${entry.model} cached`)
    assert.equal(entry.output, raw.output, `${entry.model} output`)
    assert.equal(entry.version, raw.version, `${entry.model} version`)
    assert.equal(entry.lifecycle, raw.lifecycle, `${entry.model} lifecycle`)
    assert.equal(
      entry.routedByDefault,
      raw.routed_by_default,
      `${entry.model} routed_by_default`,
    )
  }

  const evidenceVoice = Object.keys(evidence.voice_live).sort()
  const frontendVoice = VOICE_LIVE_REFERENCE_PRICES.map((v) => v.model).sort()
  assert.deepEqual(frontendVoice, evidenceVoice)
  for (const voice of VOICE_LIVE_REFERENCE_PRICES) {
    const raw = evidence.voice_live[voice.model]
    assert.equal(voice.apiVersion, raw.api_version)
    if (voice.audioPerHourUsd !== null) {
      assert.equal(voice.audioPerHourUsd, raw.audio_per_hour_usd)
    } else {
      assert.equal(voice.textInput, raw.text_input)
      assert.equal(voice.textCachedInput, raw.text_cached_input)
      assert.equal(voice.textOutput, raw.text_output)
      assert.equal(voice.audioInput, raw.audio_input)
      assert.equal(voice.audioCachedInput, raw.audio_cached_input)
      assert.equal(voice.audioOutput, raw.audio_output)
    }
  }
})

test('lookupReferenceModelPrice resolves dated routed model snapshots and case variants', () => {
  assert.equal(
    lookupReferenceModelPrice('gpt-6.1-sol-2026-09-29')?.model,
    'gpt-6.1-sol',
  )
  assert.equal(
    lookupReferenceModelPrice('gpt-6-luna-2026-09-22')?.model,
    'gpt-6-luna',
  )
  assert.equal(
    lookupReferenceModelPrice('gpt-5.6-luna-2026-07-09')?.model,
    'gpt-5.6-luna',
  )
  assert.equal(
    lookupReferenceModelPrice('gpt-6.1-terra-2026-10-26')?.model,
    'gpt-6.1-terra',
  )
  assert.equal(
    lookupReferenceModelPrice('gpt-6.2-sol-2026-11-17')?.model,
    'gpt-6.2-sol',
  )
  assert.equal(
    lookupReferenceModelPrice('llama-4-maverick-17b-128e-instruct-fp8')?.model,
    'Llama-4-Maverick-17B-128E-Instruct-FP8',
  )
  assert.equal(lookupReferenceModelPrice('DeepSeek-V4.1-Flash'), null)
  assert.equal(lookupReferenceModelPrice(''), null)
})

test('summarizeReferenceCosts prices multi-hop model-router calls per underlying model plus $0.14/1M routing fee', () => {
  assert.equal(isModelRouterDeployment('model-router'), true)
  assert.equal(isModelRouterDeployment('model-router-triage'), true)
  assert.equal(isModelRouterDeployment('gpt-6.1-sol'), false)

  const measurements: Measurement[] = [
    {
      id: 'm1',
      agent: 'Support',
      agentId: 'customer-support-escalation',
      outcome: 'completed',
      duration: 900,
      at: 1,
      deployment: 'model-router',
      reportedModels: ['gpt-6-luna', 'gpt-6.1-sol-2026-09-29'],
      usage: {
        input_tokens: 2_000_000,
        output_tokens: 200_000,
        total_tokens: 2_200_000,
        cached_tokens: 500_000,
        reasoning_tokens: 0,
      },
      modelCalls: [
        {
          reported_model: 'gpt-6-luna',
          model_status: 'reported',
          usage: {
            input_tokens: 1_000_000,
            output_tokens: 100_000,
            total_tokens: 1_100_000,
            cached_tokens: 0,
            reasoning_tokens: 0,
          },
        },
        {
          reported_model: 'gpt-6.1-sol-2026-09-29',
          model_status: 'reported',
          usage: {
            input_tokens: 1_000_000,
            output_tokens: 100_000,
            total_tokens: 1_100_000,
            cached_tokens: 500_000,
            reasoning_tokens: 0,
          },
        },
      ],
    },
    {
      id: 'm2',
      agent: 'Support',
      agentId: 'customer-support-escalation',
      outcome: 'completed',
      duration: 500,
      at: 2,
      deployment: 'model-router',
      reportedModels: ['DeepSeek-V4.1-Flash'],
      usage: {
        input_tokens: 1000,
        output_tokens: 200,
        total_tokens: 1200,
        cached_tokens: 0,
        reasoning_tokens: 0,
      },
    },
    {
      id: 'm3',
      agent: 'Hosted',
      agentId: 'hosted-agent',
      outcome: 'completed',
      duration: 400,
      at: 3,
      usage: {
        input_tokens: 500,
        output_tokens: 100,
        total_tokens: 600,
        cached_tokens: 0,
        reasoning_tokens: 0,
      },
    },
  ]

  const summary = summarizeReferenceCosts(measurements)
  assert.equal(summary.pricedCalls, 2)
  assert.equal(summary.rows.length, 2)
  // gpt-6-luna: 1M * $0.10 + 0.1M * $0.50 = $0.15; routing fee = $0.14 -> $0.29
  // gpt-6.1-sol: 0.5M * $2.00 + 0.5M * $0.10 + 0.1M * $10.00 = $2.05; routing fee = $0.14 -> $2.19
  assert.ok(Math.abs(summary.tokenCostUsd - 2.2) < 1e-9)
  assert.ok(Math.abs(summary.routingFeeUsd - 0.28) < 1e-9)
  assert.ok(Math.abs(summary.totalCostUsd - 2.48) < 1e-9)
  assert.deepEqual(summary.unpricedModels, ['DeepSeek-V4.1-Flash'])
  assert.equal(summary.unattributedRequests, 1)
  assert.equal(summary.missingUsageCalls, 0)
})
