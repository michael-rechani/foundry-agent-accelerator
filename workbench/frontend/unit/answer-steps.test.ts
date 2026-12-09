import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  askedLine,
  liveToolLabel,
  plainStep,
  receiptState,
  stepsSummary,
  turnActivitySummary,
} from '../src/answer-steps.ts'
import type { Receipt, Turn } from '../src/conversation-types.ts'

const receipt = (tool: string, agent: string | null, verified = true) =>
  ({ tool, call_id: 'call', verified, agent, output: null }) as Receipt

const turn = (receipts: Receipt[], stored = false): Turn => ({
  question: 'Check this',
  stored,
  result: {
    request_id: 'request',
    agent: 'finance-control-1a2b',
    text: 'Answer',
    receipts,
    elapsed_ms: 1200,
  },
})

describe('answer steps', () => {
  it('describes lookups from the recorded tool name only', () => {
    const current = turn([])
    assert.equal(
      plainStep(
        current,
        receipt('lookup_vendor_contract', 'finance-control-1a2b'),
      ),
      'Checked vendor contract',
    )
    assert.equal(
      plainStep(current, receipt('lookup_demo_request', null)),
      'Checked request',
    )
    assert.equal(
      plainStep(current, receipt('lookup_account_sla', null)),
      'Checked account SLA',
    )
    assert.equal(
      plainStep(current, receipt('inspect_case', null)),
      'Reviewed case',
    )
    assert.equal(
      plainStep(current, receipt('calculate_finance_control_math', null)),
      'Calculated finance control math',
    )
    assert.equal(
      plainStep(current, receipt('calculate_date_difference', null)),
      'Calculated date difference',
    )
    assert.equal(
      plainStep(current, receipt('summarize', null)),
      'Used summarize',
    )
    assert.equal(liveToolLabel('lookup_account_sla'), 'Checking account SLA…')
    assert.equal(
      liveToolLabel('calculate_finance_control_math'),
      'Running finance control math…',
    )
  })

  it('names another agent with its Lab label when one is known', () => {
    const current = turn([])
    const handoff = receipt('inspect_submission', 'finance-specialist-agent')
    assert.equal(
      plainStep(current, handoff, {
        'finance-specialist-agent': 'Finance control specialist',
      }),
      'Asked Finance control specialist',
    )
    assert.equal(plainStep(current, handoff), 'Asked Finance specialist agent')
  })

  it('summarizes what was recorded without inventing steps', () => {
    assert.equal(stepsSummary(turn([])), 'Answered directly')
    assert.equal(
      stepsSummary(
        turn([
          receipt('lookup_vendor_contract', 'finance-control-1a2b'),
          receipt('lookup_delivery_record', 'finance-control-1a2b'),
        ]),
      ),
      'Used 2 lookups',
    )
    assert.equal(
      stepsSummary(
        turn([
          receipt('inspect_submission', 'finance-specialist-agent'),
          receipt('lookup_vendor_contract', null),
        ]),
      ),
      'Asked another agent and used 1 lookup',
    )
    assert.equal(
      stepsSummary(
        turn([
          receipt('lookup_vendor_contract', null),
          receipt('lookup_support_account', null),
          receipt('calculate_finance_control_math', null),
        ]),
      ),
      'Used 2 lookups and ran 1 calculation',
    )
    assert.equal(
      stepsSummary(turn([receipt('calculate_date_difference', null)])),
      'Ran 1 calculation',
    )
  })

  it('formats calm folded turn activity summaries with timing, steps, and earlier answers', () => {
    const base = turn([
      receipt('lookup_vendor_contract', null),
      receipt('lookup_support_account', null),
      receipt('calculate_finance_control_math', null),
    ])
    base.result.elapsed_ms = 4200
    assert.equal(
      turnActivitySummary(base),
      'Worked for 4.2s · Used 2 lookups and ran 1 calculation',
    )

    const handoff = turn([
      receipt('inspect_submission', 'finance-specialist-agent'),
    ])
    handoff.result.elapsed_ms = 420
    assert.equal(
      turnActivitySummary(handoff),
      'Worked for 0.4s · Asked another agent',
    )

    const withEarlier = {
      ...turn([]),
      earlier: [base.result, handoff.result],
    }
    withEarlier.result.elapsed_ms = 390
    assert.equal(
      turnActivitySummary(withEarlier),
      'Worked for 0.4s · Answered directly · 2 earlier answers',
    )

    const withOneEarlier = {
      ...turn([]),
      earlier: [base.result],
    }
    assert.equal(
      turnActivitySummary(withOneEarlier),
      'Worked for 1.2s · Answered directly · 1 earlier answer',
    )
  })

  it('lists the other agents asked in one short line', () => {
    assert.equal(askedLine(turn([])), '')
    assert.equal(askedLine(turn([receipt('lookup_purchase_order', null)])), '')
    const intake = receipt('inspect_intake', 'intake-agent-1a2b')
    const reviewer = receipt('inspect_review', 'review-agent')
    const third = receipt('inspect_third', 'third-agent')
    assert.equal(
      askedLine(turn([intake, reviewer]), { 'intake-agent-1a2b': 'Intake' }),
      'Asked Intake, Review agent',
    )
    assert.equal(
      askedLine(turn([intake, intake, reviewer, third])),
      'Asked Intake agent, Review agent +1 more',
    )
  })

  it('never marks stored steps as live-confirmed', () => {
    const item = receipt('lookup_purchase_order', null)
    assert.equal(receiptState(turn([item]), item), 'verified')
    assert.equal(receiptState(turn([item], true), item), 'stored')
    const unverified = receipt('lookup_purchase_order', null, false)
    assert.equal(receiptState(turn([unverified]), unverified), 'unverified')
  })
})
