import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  askedLine,
  isHandoff,
  liveToolLabel,
  plainStep,
  receiptState,
  stepsSummary,
  turnActivitySummary,
  turnTimingsSummary,
  usesLinkedAgent,
} from '../src/answer-steps.ts'
import type { Receipt, Turn } from '../src/conversation-types.ts'
import { clarifyFollowUps } from '../src/follow-ups.ts'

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

  it('recognizes a linked reply even when a combined turn also has Lab receipts', () => {
    const direct = turn([])
    direct.result.agent = 'claims@2'
    assert.equal(stepsSummary(direct), 'Linked Foundry agent replied')

    const mixed = turn([receipt('lookup_vendor_contract', 'finance')], true)
    mixed.result.agent = 'auto'
    mixed.result.routing = {
      mode: 'auto',
      action: 'multi',
      target_agent_id: 'finance',
      target_agent_ids: ['finance', 'linked-0123456789abcdef01234567'],
      target_label: 'Finance + claims v2',
      fallback: false,
      triage_ms: 10,
    }
    assert.equal(usesLinkedAgent(mixed), true)
    assert.equal(
      stepsSummary(mixed),
      'Coordinated 2 specialists and used 1 lookup',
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

  it('formats coordinated multi-specialist turns without mislabeling local tools as handoffs', () => {
    const labels = {
      'customer-support-escalation-agent': 'Customer Support',
      'finance-contract-control-agent': 'Finance & Billing',
    }
    const receipts = [
      receipt('lookup_escalation_policy', 'customer-support-escalation-agent'),
      receipt('lookup_support_account', 'customer-support-escalation-agent'),
      receipt('lookup_vendor_contract', 'finance-contract-control-agent'),
      receipt('lookup_approval_matrix', 'finance-contract-control-agent'),
    ]
    const multiTurn: Turn = {
      question: 'Check SLA and invoice variance',
      stored: false,
      result: {
        request_id: 'multi-1',
        agent:
          'customer-support-escalation-agent,finance-contract-control-agent',
        text: 'Combined reply',
        receipts,
        elapsed_ms: 19400,
        routing: {
          mode: 'auto',
          action: 'multi',
          target_agent_id: 'customer-support-escalation',
          target_label: 'Customer Support + Finance & Billing',
          target_agent_ids: [
            'customer-support-escalation',
            'finance-contract-control',
          ],
          target_labels: ['Customer Support', 'Finance & Billing'],
          fallback: false,
          triage_ms: 210,
        },
      },
    }

    assert.equal(isHandoff(multiTurn, receipts[0]), false)
    assert.equal(
      plainStep(multiTurn, receipts[0], labels),
      'Customer Support · Checked escalation policy',
    )
    assert.equal(
      plainStep(multiTurn, receipts[2], labels),
      'Finance & Billing · Checked vendor contract',
    )
    assert.equal(
      stepsSummary(multiTurn),
      'Coordinated 2 specialists and used 4 lookups',
    )
    assert.equal(askedLine(multiTurn, labels), '')

    const withCalc: Turn = {
      ...multiTurn,
      result: {
        ...multiTurn.result,
        receipts: [
          receipt(
            'lookup_escalation_policy',
            'customer-support-escalation-agent',
          ),
          receipt('calculate_control_math', 'finance-contract-control-agent'),
        ],
      },
    }
    assert.equal(
      plainStep(withCalc, withCalc.result.receipts[1], labels),
      'Finance & Billing · Calculated control math',
    )
    assert.equal(
      stepsSummary(withCalc),
      'Coordinated 2 specialists, used 1 lookup, and ran 1 calculation',
    )
  })

  it('formats per-stage turn timings for the expanded drawer without cluttering the folded summary', () => {
    const withoutTimings = turn([])
    assert.equal(turnTimingsSummary(withoutTimings), null)

    const withTimings: Turn = {
      ...turn([]),
      result: {
        ...turn([]).result,
        elapsed_ms: 9400,
        timings: {
          total_ms: 9400,
          triage_ms: 300,
          specialist_ms: 9100,
        },
      },
    }
    assert.equal(
      turnActivitySummary(withTimings),
      'Worked for 9.4s · Answered directly',
    )
    assert.equal(
      turnTimingsSummary(withTimings),
      'Triage 0.3s · Specialist 9.1s',
    )
  })

  it('builds one clickable specialist chip per visible specialist for clarify turns', () => {
    const chips = clarifyFollowUps(
      [
        {
          id: 'customer-support-escalation',
          label: 'Customer Support',
          description: 'Triages support escalations.',
          prompts: [{ label: 'Try sample', text: 'Check ticket SUP-8841.' }],
        },
        {
          id: 'finance-contract-control',
          label: 'Finance & Billing',
          description: 'Reconciles invoices.',
          prompts: [],
        },
        {
          id: 'agent-designer',
          label: 'Agent designer',
          description: 'Builds agents.',
          prompts: [{ label: 'Build', text: 'Build an agent' }],
        },
      ],
      ['customer-support-escalation', 'finance-contract-control'],
    )
    assert.deepEqual(chips, [
      { label: 'Customer Support', text: 'Check ticket SUP-8841.' },
      {
        label: 'Finance & Billing',
        text: 'Help me with Finance & Billing: Reconciles invoices.',
      },
    ])
  })
})
