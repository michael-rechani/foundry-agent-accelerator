import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  blockedStart,
  parseStatus,
  parseTestSets,
  qualityOverBudget,
  qualityEstimateMissing,
  type EvaluateStatus,
} from '../src/evaluate.ts'
import {
  isExternal,
  parseEvaluatorScores,
  parseQualityDeltas,
  qualityDeltaText,
  qualitySpendText,
  qualityUsdAtMost,
  qualityValue,
  scoreText,
} from '../src/quality-scores.ts'

const capped: EvaluateStatus = {
  enabled: true,
  paused: false,
  reason: '',
  perRunCapUsd: 1,
  remainingTurns: null,
  foundryProject: '',
  keepText: null,
}

describe('quality scores', () => {
  it('reads the offer and the per-answer estimate only when the Lab sends them', () => {
    assert.equal(parseStatus({ enabled: true }).qualityScores, undefined)
    const status = parseStatus({
      enabled: true,
      qualityScores: {
        available: false,
        judgeDeployment: null,
        evaluators: [{ key: 'relevance', label: 'Relevance', scale: '1-5' }],
        reason: 'No judge.',
      },
    })
    assert.deepEqual(status.qualityScores, {
      available: false,
      judgeDeployment: null,
      evaluators: [{ key: 'relevance', label: 'Relevance', scale: '1-5' }],
      reason: 'No judge.',
    })
    const estimate = { calls: 2, callsAtMost: 2, usdLikely: 0, usdAtMost: 0 }
    const [plain, scored] = parseTestSets([
      { id: 'a', label: 'A', caseCount: 2, estimate },
      {
        id: 'b',
        label: 'B',
        caseCount: 2,
        estimate,
        qualityEstimate: {
          judgeDeployment: 'judge',
          evaluators: ['relevance'],
          perAnswerUsdAtMost: 0.01,
        },
      },
    ])
    assert.equal('qualityEstimate' in plain, false)
    assert.equal(qualityUsdAtMost(plain.qualityEstimate, 6), null)
    assert.ok(
      Math.abs((qualityUsdAtMost(scored.qualityEstimate, 6) ?? 0) - 0.06) <
        1e-9,
    )
  })

  it('never starts a scored run without an estimate for the judge it offers now', () => {
    const estimate = {
      calls: 4,
      callsAtMost: 4,
      usdLikely: 0.5,
      usdAtMost: 0.5,
    }
    const quality = {
      judgeDeployment: 'judge',
      evaluators: ['relevance'],
      perAnswerUsdAtMost: 0.01,
    }
    const offered = {
      available: true,
      judgeDeployment: 'judge',
      evaluators: [],
      reason: '',
    }
    // Test sets loaded while judge discovery failed; a later status retry found the judge.
    const usd = qualityUsdAtMost(undefined, 4, offered)
    assert.equal(usd, null)
    assert.deepEqual(blockedStart(capped, estimate, 4, usd, true), {
      problem: 'quality_unavailable',
      text: qualityEstimateMissing,
    })
    assert.equal(
      qualityUsdAtMost(quality, 4, { ...offered, judgeDeployment: 'other' }),
      null,
    )
    assert.equal(
      qualityUsdAtMost(quality, 4, { ...offered, available: false }),
      null,
    )
    const priced = qualityUsdAtMost(quality, 4, offered)
    assert.equal(blockedStart(capped, estimate, 4, priced, true), null)
    assert.equal(blockedStart(capped, estimate, 4, null, false), null)
  })

  it('blocks a start only when quality scores push it over the cap', () => {
    const estimate = {
      calls: 4,
      callsAtMost: 4,
      usdLikely: 0.5,
      usdAtMost: 0.8,
    }
    assert.equal(blockedStart(capped, estimate, 4, 0.1), null)
    assert.deepEqual(blockedStart(capped, estimate, 4, 0.3), {
      problem: 'over_budget',
      text: qualityOverBudget,
    })
    assert.notEqual(
      blockedStart(capped, { ...estimate, usdAtMost: 2 }, 4, 0.3)?.text,
      qualityOverBudget,
    )
  })

  it('never shows a number for an evaluator that was not measured', () => {
    const scores = parseEvaluatorScores({
      relevance: {
        label: 'Relevance',
        source: 'Foundry builtin.relevance',
        judge_deployment: 'judge',
        scale: '1-5',
        status: 'measured',
        mean: 4.256,
        stdev: 0.4,
        scored: 4,
        sent: 4,
      },
      tool_call_accuracy: {
        label: 'Tool Call Accuracy',
        scale: 'pass/fail',
        status: 'unavailable',
        mean: 0,
        scored: 0,
        sent: 0,
        reason: 'The agent made no tool calls.',
      },
      task_adherence: {
        label: 'Task Adherence',
        scale: 'pass/fail',
        status: 'measured',
        mean: 0.75,
        scored: 4,
        sent: 4,
      },
    })
    assert.ok(scores)
    assert.equal(scoreText(scores.relevance), '4.26 of 5')
    assert.equal(scoreText(scores.task_adherence), '75% passed')
    assert.equal(scoreText(scores.tool_call_accuracy), null)
    assert.equal(
      scores.tool_call_accuracy.reason,
      'The agent made no tool calls.',
    )
    assert.equal(parseEvaluatorScores({}), undefined)
  })

  it('words changes on each scale', () => {
    assert.equal(qualityDeltaText('1-5', 0.25), '+0.25')
    assert.equal(qualityDeltaText('1-5', -0.5), '−0.50')
    assert.equal(qualityDeltaText('pass/fail', 0.1), '+10 points')
    assert.equal(qualityDeltaText('pass/fail', -0.01), '−1 point')
    assert.equal(qualityValue('pass/fail', null), null)
  })

  it('reads an external evaluator on its own scale, labeled with its source', () => {
    const source = 'External mine.py:brief sha256:0123456789ab'
    const scores = parseEvaluatorScores({
      brief: {
        label: 'Brief',
        source,
        scale: '0-1',
        status: 'measured',
        mean: 0.82,
        scored: 4,
        sent: 4,
      },
    })
    assert.ok(scores)
    assert.equal(scoreText(scores.brief), '0.82 of 1')
    assert.equal(scores.brief.judgeDeployment, '')
    assert.equal(isExternal(scores.brief.source), true)
    assert.equal(isExternal('Foundry builtin.relevance'), false)
    assert.equal(qualityDeltaText('0-1', -0.1), '−0.10')
    const deltas = parseQualityDeltas({
      b: { brief: { label: 'Brief', source, scale: '0-1', delta: 0.1 } },
    })
    assert.deepEqual([deltas.b[0].source, deltas.b[0].scale], [source, '0-1'])
  })

  it('keeps a missing delta with its reason', () => {
    assert.deepEqual(
      parseQualityDeltas({
        b: {
          relevance: {
            label: 'Relevance',
            scale: '1-5',
            baseline: 4,
            mean: null,
            delta: null,
            reason: 'Relevance was not measured in both runs.',
          },
        },
        c: {},
      }),
      {
        b: [
          {
            key: 'relevance',
            label: 'Relevance',
            scale: '1-5',
            baseline: 4,
            mean: null,
            delta: null,
            reason: 'Relevance was not measured in both runs.',
          },
        ],
      },
    )
  })

  it('counts unknown evaluator spend at its worst case', () => {
    const quality = {
      judgeDeployment: 'judge',
      evaluators: ['relevance'],
      state: 'done' as const,
      spentUsd: 0.012,
      unknownCostUsd: 0,
      reservedUsd: 0,
      perAnswerUsdAtMost: 0.01,
    }
    const money = (value: number) => `$${value.toFixed(3)}`
    assert.doesNotMatch(qualitySpendText(quality, money), /worst case/)
    assert.match(
      qualitySpendText({ ...quality, unknownCostUsd: 0.02 }, money),
      /\$0\.012 .*plus up to \$0\.020 not reported, counted at its worst case/,
    )
  })
})
