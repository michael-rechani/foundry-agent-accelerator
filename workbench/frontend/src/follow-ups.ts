export type FollowUp = { label: string; text: string }

// Next steps offered under the latest answer of a guided agent. They match
// the options the agent's instructions say it offers.
const FOLLOW_UPS: Record<string, FollowUp[]> = {
  'library-customer-support-escalation': [
    {
      label: 'Check credit authority and triggers',
      text: "Who needs to approve the credit, and what triggers an escalation right now? Don't approve or deny any credit.",
    },
    {
      label: 'Draft the customer update',
      text: 'Draft a calm UNSENT DRAFT customer update I can send without promising a credit or ETA.',
    },
    {
      label: 'Questions for engineering',
      text: 'What do we still need engineering to confirm before we call severity or an SLA breach?',
    },
  ],
  'library-finance-contract-control': [
    {
      label: 'Show the variance breakdown',
      text: 'Break down how each dollar of the variance adds up without double-counting, and keep contract-term conflicts separate.',
    },
    {
      label: 'List approval gates',
      text: 'Who across Finance, Procurement, and Legal needs to sign off before we pay or hold this invoice?',
    },
    {
      label: 'Draft the vendor notice',
      text: 'Draft a clear UNSENT DRAFT note to the vendor flagging the billing gaps and term conflicts without approving payment.',
    },
  ],
  'library-field-ops-copilot': [
    {
      label: 'Check mandatory safety gates',
      text: 'Walk me through the lockout/tagout, zero-energy, and PPE checks I have to finish before opening the guard.',
    },
    {
      label: 'Show missing field checks',
      text: 'What readings or safety confirmations are we still missing?',
    },
    {
      label: 'Draft the site-lead note',
      text: 'Draft a short UNSENT DRAFT escalation note I can send to the site lead.',
    },
  ],
}

export function followUpsFor(agentId: string | undefined): FollowUp[] {
  return (agentId && FOLLOW_UPS[agentId]) || []
}
