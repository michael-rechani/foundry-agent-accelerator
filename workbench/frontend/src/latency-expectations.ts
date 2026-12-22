// What to tell people about waiting for an answer. Uses erasable TypeScript
// only so `node --test` can import it directly.

// Median seconds to a complete answer, measured on the deployed Lab. `first`
// is the first question in a chat (a cold agent session); `followUp` is a
// later question in the same chat. To update, re-measure and edit this table
// and MEASURED_ON. The empty-state line and the wait hint both read from here.
export const MEASURED_ON = 'Dec 2026'
export const MEDIAN_ANSWER_SECONDS: Readonly<
  Record<string, { first: number; followUp: number }>
> = {
  'customer-support-escalation': { first: 13.9, followUp: 9.4 },
  'finance-contract-control': { first: 18.7, followUp: 14.1 },
  'purchasing-order-assistant': { first: 16.2, followUp: 11.2 },
  'document-intake': { first: 5.1, followUp: 4.5 },
  auto: { first: 17.7, followUp: 12.9 },
}

// Shown under the agent's description before the first question.
export function firstAnswerLine(
  agentId: string | undefined,
): string | undefined {
  if (!agentId || !Object.hasOwn(MEDIAN_ANSWER_SECONDS, agentId)) {
    return undefined
  }
  const { first, followUp } = MEDIAN_ANSWER_SECONDS[agentId]
  const firstSeconds = Math.round(first)
  const followUpSeconds = Math.round(followUp)
  const source = `Measured on the deployed Lab in ${MEASURED_ON}.`
  if (firstSeconds === followUpSeconds) {
    return `Typical reply time: about ${firstSeconds} seconds, including follow-ups. ${source}`
  }
  return `Typical reply time: about ${firstSeconds} seconds for the first answer and about ${followUpSeconds} seconds for follow-ups. ${source}`
}

// Most answers finish well after this, so the hint appears while people are
// still waiting instead of after they have given up.
export const WAIT_HINT_AFTER_SECONDS = 7
const longWaitAfterSeconds = 30
// Agents that hand work to specialists take 30 to 60 seconds on their own.
const longDelegatedWaitAfterSeconds = 90

export function waitingHint({
  elapsed,
  followUp,
  delegates,
}: {
  elapsed: number
  followUp: boolean
  delegates: boolean
}): string {
  if (elapsed < WAIT_HINT_AFTER_SECONDS) return ''
  if (
    elapsed >=
    (delegates ? longDelegatedWaitAfterSeconds : longWaitAfterSeconds)
  ) {
    return 'Still working. This is taking longer than usual. You can keep waiting, or stop and try again.'
  }
  if (delegates)
    return 'Handing the check to specialist agents usually takes 30 to 60 seconds.'
  if (followUp) return 'Follow-up answers usually take 5 to 15 seconds.'
  return 'The first answer from a cold agent usually takes 10 to 20 seconds; follow-ups are faster.'
}
