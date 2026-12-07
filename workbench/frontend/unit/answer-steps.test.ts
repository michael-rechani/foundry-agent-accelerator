import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  askedLine,
  plainStep,
  receiptState,
  stepsSummary,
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
      'Looked up the vendor contract',
    )
    assert.equal(
      plainStep(current, receipt('lookup_demo_request', null)),
      'Looked up the request',
    )
    assert.equal(
      plainStep(current, receipt('inspect_case', null)),
      'Checked the case',
    )
    assert.equal(
      plainStep(current, receipt('calculate_finance_control_math', null)),
      'Calculated the finance control math',
    )
    assert.equal(
      plainStep(current, receipt('calculate_date_difference', null)),
      'Calculated the date difference',
    )
    assert.equal(
      plainStep(current, receipt('summarize', null)),
      'Used summarize',
    )
  })

  it('names another agent with its Lab label when one is known', () => {
    const current = turn([])
    const handoff = receipt('inspect_submission', 'finance-specialist-agent')
    assert.equal(
      plainStep(current, handoff, {
        'finance-specialist-agent': 'Finance control specialist',
      }),
      'Asked the Finance control specialist for its part of the answer',
    )
    assert.equal(
      plainStep(current, handoff),
      'Asked the Finance specialist agent for its part of the answer',
    )
  })

  it('summarizes what was recorded without inventing steps', () => {
    assert.equal(stepsSummary(turn([])), 'No lookups or other agents recorded')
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
