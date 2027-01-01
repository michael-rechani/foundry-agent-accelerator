import { ArrowLeft, ArrowRight } from 'lucide-react'
import { Bar, VerdictBadge } from '../benchmarks/compare/parts'
import { Mark } from '../evaluate-report/CaseEvidence'
import { dollars, seconds } from '../experiments'
import type { TourAgent, TourComparison } from './recorded-api'
import '../benchmarks/compare/compare.css'

export const support = 'customer-support-escalation'
export const comparePath = 'benchmarks/compare'

export function SamplePrompt({ prompt }: { prompt: string }) {
  return (
    <details className="tour-disclosure">
      <summary>Sample prompt</summary>
      <p className="tour-prompt">{prompt}</p>
    </details>
  )
}

function Summary({
  comparison,
  link,
}: {
  comparison: TourComparison
  link: string
}) {
  const { setups, cases, verdict, title, repeat, basis, recordedOn } =
    comparison
  const uncertain = verdict === 'inconclusive'
  return (
    <section
      className="tour-panel tour-decision"
      aria-labelledby="tour-finding"
    >
      <h2 id="tour-finding">
        GPT-4.1 mini replied faster, but fewer answers passed the checks.
      </h2>
      <p className="tour-verdict">
        <VerdictBadge
          verdict={verdict}
          label={uncertain ? 'Inconclusive' : 'Regression'}
        />
        {comparison.finding}
      </p>
      <table className="tour-results tour-pair">
        <caption>
          Same instructions · {cases} cases · {setups[0].repeats}{' '}
          {setups[0].repeats === 1 ? 'repeat' : 'repeats'} each · Recorded{' '}
          {recordedOn}
        </caption>
        <thead>
          <tr>
            <th scope="col">Setup</th>
            <th scope="col">Answers passed</th>
            <th scope="col">Median reply</th>
            <th scope="col">Est. cost per 100 conversations</th>
          </tr>
        </thead>
        <tbody>
          {setups.map((setup, index) => (
            <tr key={setup.name}>
              <th scope="row">
                {setup.name}
                <span className="tour-served">Served by {setup.served}</span>
              </th>
              <td>
                {setup.passes} / {setup.runs}
              </td>
              <td>
                {seconds(setup.medianSeconds)}
                <Bar
                  value={setup.medianSeconds}
                  max={setups[0].medianSeconds}
                  tone={index ? 'compared' : 'baseline'}
                />
              </td>
              <td>{dollars(setup.costPer100)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="tour-caption">
        {basis
          ? `Both estimates use the same USD list prices: ${basis}.`
          : 'No shared price basis recorded. Costs unavailable.'}
      </p>
      <div className="tour-next">
        <div>
          <strong>{title}</strong>
          <p>See which check the faster setup missed.</p>
        </div>
        <a
          className="tour-action tour-primary"
          href={`${link}&repeat=${repeat}`}
        >
          Inspect repeat {repeat} <ArrowRight size={16} aria-hidden="true" />
        </a>
      </div>
      <p className="tour-caption">
        These checks test specific requirements, not overall correctness. Chat
        and Evaluate use a separate recording.
      </p>
    </section>
  )
}

function Evidence({
  comparison,
  link,
  repeat,
}: {
  comparison: TourComparison
  link: string
  repeat: number
}) {
  const { setups, title, prompt, caseId } = comparison
  return (
    <section className="tour-panel tour-decision" aria-labelledby="tour-case">
      <h2 id="tour-case">{title}</h2>
      <p>{comparison.check}</p>
      <SamplePrompt prompt={prompt} />
      <nav className="tour-repeats" aria-label="Recorded repeats">
        {setups[0].attempts.map((attempt, index) => (
          <a
            key={attempt.repeat}
            href={`${link}&repeat=${attempt.repeat}`}
            aria-current={repeat === attempt.repeat ? 'page' : undefined}
          >
            Repeat {attempt.repeat}
            {setups.map((setup) => {
              const { outcome } = setup.attempts[index]
              return (
                <span key={setup.name}>
                  <Mark outcome={outcome} />
                  <span className="visually-hidden">
                    {setup.name}:{' '}
                    {outcome === 'passed' ? 'passed' : 'failed check'}
                  </span>
                </span>
              )
            })}
          </a>
        ))}
      </nav>
      <p className="tour-caption">
        Marks show the router first, then the pinned model. Each setup ran its
        repeats independently.
      </p>
      <div className="tour-attempts">
        {setups.map(({ name, attempts }) => {
          const attempt = attempts.find((item) => item.repeat === repeat)!
          return (
            <section key={name} aria-label={`${name}, repeat ${repeat}`}>
              <h3>{name}</h3>
              <p>
                <Mark outcome={attempt.outcome} />{' '}
                <strong>
                  {attempt.outcome === 'passed'
                    ? 'Passed the recorded checks'
                    : 'Failed a recorded check'}
                </strong>
                {' · '}
                {seconds(attempt.seconds)}
              </p>
              {attempt.reason && (
                <p>
                  Checker finding: <code>{attempt.reason}</code>
                </p>
              )}
            </section>
          )
        })}
      </div>
      <p>
        The report kept the check results and timings, not the answer text. The
        reply in Chat is from another run.
      </p>
      <p className="tour-caption">
        Case: {caseId} · Repeat {repeat} · Recorded {comparison.recordedOn}
      </p>
    </section>
  )
}

export function Comparison({
  agent,
  query,
}: {
  agent: TourAgent
  query: URLSearchParams
}) {
  const { comparison } = agent
  const summary = `#${comparePath}?agent=${agent.id}`
  if (!comparison)
    return (
      <section className="tour-panel">
        <h2>No matched comparison for {agent.label}</h2>
        <p>
          The tour has one evaluation for this agent, but no second setup tested
          on the same cases.
        </p>
        <a className="tour-action" href={`#${comparePath}?agent=${support}`}>
          Open a separate example: Customer Support{' '}
          <ArrowRight size={16} aria-hidden="true" />
        </a>
      </section>
    )
  const link = `${summary}&case=${comparison.caseId}`
  const repeat = query.get('repeat')
  if (!query.has('case') && repeat === null)
    return <Summary comparison={comparison} link={link} />
  const found =
    query.get('case') === comparison.caseId &&
    comparison.setups.every((setup) =>
      setup.attempts.some((attempt) => String(attempt.repeat) === repeat),
    )
  return (
    <>
      <a className="tour-back" href={summary}>
        <ArrowLeft size={16} aria-hidden="true" /> Back to comparison
      </a>
      {found ? (
        <Evidence comparison={comparison} link={link} repeat={Number(repeat)} />
      ) : (
        <p role="status">The linked case or repeat is not in this recording.</p>
      )}
    </>
  )
}
