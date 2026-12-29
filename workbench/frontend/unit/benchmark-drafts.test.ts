import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  approvedCases,
  parseDraftResult,
  parseDraftStatus,
  parseSpend,
  reviewCounts,
  toJsonl,
  type ReviewedProposal,
} from '../src/benchmarks/drafts.ts'

const proposal = (
  id: string,
  decision: ReviewedProposal['decision'],
  question = `Question ${id}?`,
  expectedPoint = '',
): ReviewedProposal => ({
  id,
  category: 'grounded',
  question,
  expectedPoint,
  reason: 'Because.',
  decision,
})

describe('question drafting', () => {
  it('reads a status, hiding drafting unless the Lab offers it', () => {
    assert.deepEqual(parseDraftStatus({ enabled: false }), {
      enabled: false,
      configured: false,
      reason: '',
      allowanceUsd: null,
      todayUsd: null,
      maxProposals: 8,
      maxInstructionCharacters: 4000,
      estimate: null,
    })
    const on = parseDraftStatus({
      enabled: true,
      allowanceUsd: 1,
      todayUsd: 0.25,
      estimate: {
        calls: 1,
        usdLikely: 0.004,
        usdAtMost: -1,
        maxOutputTokens: 4000,
      },
    })
    assert.equal(on.configured, true)
    assert.deepEqual([on.allowanceUsd, on.todayUsd], [1, 0.25])
    assert.deepEqual(on.estimate, {
      calls: 1,
      usdLikely: 0.004,
      usdAtMost: null,
      maxOutputTokens: 4000,
    })
  })

  it('reads spend counted against the daily allowance, and never reports an unknown cost', () => {
    assert.equal(parseSpend({ usd: 0.01 }), null)
    assert.deepEqual(
      parseSpend({
        usd: null,
        countedUsd: 0.0076,
        todayUsd: 0.0123,
        allowanceUsd: 1,
      }),
      { usd: null, countedUsd: 0.0076, todayUsd: 0.0123, allowanceUsd: 1 },
    )
  })

  it('rejects a reply it cannot read rather than guessing', () => {
    assert.throws(() => parseDraftResult({ proposals: [{ id: 'a' }] }))
    assert.deepEqual(
      parseDraftResult({
        proposals: [
          { id: 'a', category: 'missing', question: 'Q?', reason: 'R' },
        ],
        dropped: [{}, {}],
      }),
      {
        proposals: [
          {
            id: 'a',
            category: 'missing',
            question: 'Q?',
            expectedPoint: '',
            reason: 'R',
          },
        ],
        dropped: 2,
        spend: null,
      },
    )
  })

  it('saves only approved questions, with the edits, tagged as drafted', () => {
    const items = [
      proposal('a', 'approved', '  Edited question?  ', ' 30 days '),
      proposal('b', 'rejected'),
      proposal('c', 'pending'),
      proposal('d', 'approved', 'Wo ist meine Bestellung?'),
    ]
    assert.deepEqual(reviewCounts(items), {
      approved: 2,
      rejected: 1,
      pending: 1,
    })
    const cases = approvedCases(items)
    assert.deepEqual(
      cases.map((item) => [item.inputs.question, item.outputs.expected_point]),
      [
        ['Edited question?', '30 days'],
        ['Wo ist meine Bestellung?', ''],
      ],
    )
    assert.deepEqual(cases[0].metadata, {
      category: 'grounded',
      source: 'ai-draft',
    })
    const lines = toJsonl(cases).trimEnd().split('\n')
    assert.deepEqual(
      lines.map((line) => JSON.parse(line)),
      cases,
    )
  })
})
