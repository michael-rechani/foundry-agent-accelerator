import { repeatCount, type EvaluateStatus, type TestSet } from '../evaluate'
import { planUsd, type Advice, type Choice } from './run-plan'

export function RunPlan({
  id,
  status,
  reservation,
  targets,
  turns,
  advice,
  targetLabel,
  onChoose,
  starting,
}: {
  id: string
  status: EvaluateStatus
  reservation: number | null
  targets: { id: string; set: TestSet }[]
  turns: number
  advice: Advice
  targetLabel: (id: string) => string
  onChoose: (choice: Choice) => void
  starting: boolean
}) {
  const { perRunCapUsd: cap, remainingTurns: remaining } = status
  const overCap = cap !== null && reservation !== null && reservation > cap
  const overTurns = remaining !== null && turns > remaining
  const routerBounds = targets.map((item) => item.set.routerBound)
  const foundry = targets.some((item) => item.id.startsWith('foundry:'))
  const { choice, suite } = advice
  return (
    <div className="eval-plan" id={id} role="status" aria-atomic="true">
      {reservation === null ? (
        targets.some(
          ({ set }) =>
            (set.own?.perQuestion ?? set.estimate).usdAtMost === null ||
            set.perAnswerUsdAtMost === null,
        ) && (
          <p className="exp-notice eval-notice eval-block-no_list_price">
            <strong>Pricing unavailable.</strong> Choose a priced target or ask
            your Lab admin to check model prices.
          </p>
        )
      ) : overCap || overTurns ? (
        <p className="exp-notice eval-notice eval-block-over_budget">
          <strong>Over budget.</strong>
          {overCap && ' The reservation exceeds the run cap.'}
          {overTurns &&
            ` Needs ${turns} turns; ${remaining} left today. Try again tomorrow.`}
        </p>
      ) : (
        <p className="eval-notice">
          <strong>
            {cap === null
              ? 'Run cap unavailable. Refresh the Lab.'
              : 'Fits the budget.'}
          </strong>{' '}
          The reservation is an estimate, not a bill.
        </p>
      )}
      {(routerBounds.some(Boolean) || foundry) && (
        <p className="eval-hint">
          {routerBounds.includes('full')
            ? 'Without a verified Router list, the Lab reserves for the most expensive listed model plus the routing fee. '
            : routerBounds.includes('verified')
              ? 'Router reservation: most expensive verified candidate plus the routing fee. '
              : ''}
          {foundry && 'Foundry tools may cost extra.'}
        </p>
      )}
      <p className="eval-notice">
        <strong>{advice.plan}.</strong> {advice.evidence}
      </p>
      {advice.minimum && (
        <p className="eval-hint">{advice.minimum} Safety drops are separate.</p>
      )}
      {advice.unavailable && <p className="eval-hint">{advice.unavailable}</p>}
      {suite && (
        <p className="eval-notice">
          In Configure, use a saved suite with {suite.cases} distinct cases and{' '}
          {repeatCount(suite.repeats)} for{' '}
          {suite.targets.map(targetLabel).join(' and ')} ({planUsd(suite.usd)}).
        </p>
      )}
      {choice && (
        <button
          type="button"
          className="eval-secondary"
          disabled={starting}
          onClick={() => onChoose(choice)}
        >
          Use {repeatCount(choice.repeats)}
          {choice.targets.length !== targets.length &&
            ` for only ${choice.targets.map(targetLabel).join(' and ')}`}{' '}
          ({planUsd(choice.usd)})
        </button>
      )}
    </div>
  )
}
