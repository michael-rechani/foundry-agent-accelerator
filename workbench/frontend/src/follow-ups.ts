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
      text: 'Show how each overcharge adds up without counting any dollar twice, and keep the changed agreement terms separate.',
    },
    {
      label: 'Who needs to sign off?',
      text: 'Who across Billing, Finance, Procurement, and Legal needs to sign off before we adjust, credit, or pay this statement?',
    },
    {
      label: 'Draft a calm reply',
      text: 'Draft a clear reply pointing out the billing gaps and changed terms — for me to review before sending.',
    },
  ],
  'library-purchasing-order-assistant': [
    {
      label: 'What if sales tax is 8%?',
      text: 'Recalculate the 45-chair quote with 8% sales tax vs. tax-exempt status — does tax push us into the 3-quote bid tier?',
    },
    {
      label: 'Who needs to approve this?',
      text: 'Who needs to approve an over-budget purchase request, and what quotes or documents are still missing?',
    },
    {
      label: 'Draft a purchase request',
      text: 'Draft a concise purchase request summary for our department lead and procurement to review — without placing any order.',
    },
  ],
}

export function followUpsFor(agentId: string | undefined): FollowUp[] {
  if (!agentId) return []
  return FOLLOW_UPS[agentId] || FOLLOW_UPS[`library-${agentId}`] || []
}
