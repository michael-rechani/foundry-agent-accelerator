// What to tell people while they wait for an answer. Uses erasable TypeScript
// only so `node --test` can import it directly.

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
