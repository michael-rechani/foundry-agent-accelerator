export type FollowUp = { label: string; text: string }

// Next steps offered under the latest answer of a guided agent. They match
// the options the agent's instructions say it offers.
const FOLLOW_UPS: Record<string, FollowUp[]> = {
  'library-customer-support-escalation': [
    {
      label: 'Who approves the credit?',
      text: "Who needs to approve the credit, and why does this ticket need an immediate handoff right now? Don't approve or deny any credit.",
    },
    {
      label: 'Draft a customer reply',
      text: 'Draft a calm customer update I can review before sending — without promising a credit or fix time.',
    },
    {
      label: 'Questions for engineering',
      text: 'What do we still need engineering to confirm before we call severity or a missed service target?',
    },
  ],
  'library-finance-contract-control': [
    {
      label: 'Break down the overcharges',
      text: 'Show how each overcharge adds up without counting any dollar twice, and keep the changed contract terms separate.',
    },
    {
      label: 'Who needs to sign off?',
      text: 'Who across Finance, Procurement, and Legal needs to sign off before we pay or hold this invoice?',
    },
    {
      label: 'Draft a note to the vendor',
      text: 'Draft a clear note to the vendor pointing out the billing gaps and changed terms — for me to review before sending.',
    },
  ],
  'library-field-ops-copilot': [
    {
      label: 'Power-off & safety gear steps',
      text: 'Walk me through shutting off power, confirming it is completely off, and wearing safety gear before opening the guard.',
    },
    {
      label: 'What checks are missing?',
      text: 'What readings or safety checks are we still missing?',
    },
    {
      label: 'Draft a note to the supervisor',
      text: 'Draft a short note for the supervisor that I can review before sending.',
    },
  ],
}

export function followUpsFor(agentId: string | undefined): FollowUp[] {
  if (!agentId) return []
  return FOLLOW_UPS[agentId] || FOLLOW_UPS[`library-${agentId}`] || []
}
