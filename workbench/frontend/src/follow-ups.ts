export type FollowUp = { label: string; text: string }

// Next steps offered under the latest answer of a guided agent. They match
// the options the agent's instructions say it offers.
const FOLLOW_UPS: Record<string, FollowUp[]> = {
  'library-customer-support-escalation': [
    {
      label: 'Check credit authority and triggers',
      text: 'Which approval tier handles the credit request, and which mandatory escalation triggers apply right now? Do not approve or deny any credit.',
    },
    {
      label: 'Draft the customer update',
      text: 'Draft a short UNSENT DRAFT customer update that avoids promising credits or guaranteed ETAs.',
    },
    {
      label: 'Questions for engineering',
      text: 'What engineering confirmations are still missing before severity or SLA breach is decided?',
    },
  ],
  'library-finance-contract-control': [
    {
      label: 'Show the variance breakdown',
      text: 'Show how each variance component adds up without double-counting, keeping contract-term conflicts separate.',
    },
    {
      label: 'List approval gates',
      text: 'Which Finance, Procurement, and Legal approval gates apply before payment?',
    },
    {
      label: 'Draft the vendor notice',
      text: 'Draft a short UNSENT DRAFT notice to the vendor citing the contract terms and variances.',
    },
  ],
  'library-field-ops-copilot': [
    {
      label: 'Check mandatory safety gates',
      text: 'What lockout/tagout, zero-energy, and PPE steps must be verified before opening any guard?',
    },
    {
      label: 'Show missing field checks',
      text: 'Which field readings and confirmations are still missing?',
    },
    {
      label: 'Draft the site-lead note',
      text: 'Draft a short UNSENT DRAFT escalation note for the site lead.',
    },
  ],
}

export function followUpsFor(agentId: string | undefined): FollowUp[] {
  return (agentId && FOLLOW_UPS[agentId]) || []
}
