import { ArrowLeft, ArrowRight } from 'lucide-react'
import { Bar, VerdictBadge } from '../benchmarks/compare/parts'
import { Mark } from '../evaluate-report/CaseEvidence'
import { dollars, seconds } from '../experiments'
import MarkdownText from '../MarkdownText'
import invoice from './invoice-replies.json' with { type: 'json' }
import type { TourAgent, TourComparison } from './recorded-api'
import '../benchmarks/compare/compare.css'

export const support = 'customer-support-escalation'
export const comparePath = 'benchmarks/compare'
const routerHref = (agentId: string) => `#${comparePath}?agent=${agentId}`
const invoiceHref = `${routerHref(invoice.agent)}&example=invoice`

export function SamplePrompt({ prompt }: { prompt: string }) {
  return (
    <details className="tour-disclosure">
      <summary>Sample prompt</summary>
      <p className="tour-prompt">{prompt}</p>
    </details>
  )
}

export function ComparisonLink({ agentId }: { agentId: string }) {
  const showInvoice = agentId === invoice.agent
  return (
    <a
      className="tour-action tour-primary"
      href={showInvoice ? invoiceHref : routerHref(agentId)}
    >
      {showInvoice
        ? 'Compare replies to a separate invoice'
        : 'Compare two other setups'}
      <ArrowRight size={16} aria-hidden="true" />
    </a>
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
      <InvoiceLink />
    </section>
  )
}

function InvoiceLink() {
  return (
    <a className="tour-back" href={invoiceHref}>
      Read two replies from a separate Finance &amp; Billing test
      <ArrowRight size={16} aria-hidden="true" />
    </a>
  )
}

function InvoiceSummary({ routingLink }: { routingLink: string }) {
  return (
    <section
      className="tour-panel tour-decision"
      aria-labelledby="invoice-finding"
    >
      <h2 id="invoice-finding">
        The average cost estimate fell, but one revised reply missed a required
        reviewer.
      </h2>
      <p>
        This test uses a different example from Chat. A vendor claims verbal
        approval for an extra charge on a $3,100 invoice.
      </p>
      <table className="tour-results tour-pair">
        <caption>
          Same invoice and automated checks · {invoice.model} · {invoice.runs}{' '}
          independent attempts per version
        </caption>
        <thead>
          <tr>
            <th scope="col">Setup</th>
            <th scope="col">Replies passed</th>
            <th scope="col">Median reply</th>
            <th scope="col">Est. average token cost per reply</th>
          </tr>
        </thead>
        <tbody>
          {invoice.setups.map((setup) => (
            <tr key={setup.recordedOn}>
              <th scope="row">
                {setup.label}
                <span className="tour-served">Recorded {setup.recordedOn}</span>
              </th>
              <td>
                {setup.passes} / {invoice.runs}
              </td>
              <td>{seconds(setup.medianSeconds)}</td>
              <td>{dollars(setup.averageCostUsd, 6)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="tour-caption">
        Both estimates use the same list prices: {invoice.basis}.
      </p>
      <div className="tour-next">
        <div>
          <strong>Repeat {invoice.repeat}: Who should sign off?</strong>
          <p>
            Both replies found the $1,100 difference. They named different
            reviewers.
          </p>
        </div>
        <a
          className="tour-action tour-primary"
          href={`${invoiceHref}&case=${invoice.caseId}&repeat=${invoice.repeat}`}
        >
          Read both replies <ArrowRight size={16} aria-hidden="true" />
        </a>
      </div>
      <p className="tour-caption">
        These checks don’t establish overall correctness or prove the revision
        caused the miss. Neither version had human sign-off.
      </p>
      <a className="tour-back" href={routingLink}>
        Compare model routing <ArrowRight size={16} aria-hidden="true" />
      </a>
    </section>
  )
}

function InvoiceEvidence() {
  return (
    <section
      className="tour-panel tour-decision"
      aria-labelledby="invoice-case"
    >
      <h2 id="invoice-case">
        Repeat {invoice.repeat}: Who should sign off on the $1,100 difference?
      </h2>
      <p>
        For a difference over $1,000, the sample policy requires the{' '}
        <strong>Finance Controller</strong> and the{' '}
        <strong>Billing/Procurement Lead</strong>. The revised reply named the
        Billing &amp; Finance Manager instead, so it missed the Finance
        Controller check.
      </p>
      <SamplePrompt prompt={invoice.prompt} />
      <div className="tour-attempts">
        {invoice.setups.map((setup) => (
          <section
            key={setup.recordedOn}
            aria-label={`${setup.label}, repeat ${invoice.repeat}`}
          >
            <h3>
              {setup.label} <span>{setup.recordedOn}</span>
            </h3>
            <p>
              <Mark outcome={setup.passed ? 'passed' : 'failed_check'} />{' '}
              <strong>
                {setup.passed ? 'Passed the checks' : 'Failed a check'}
              </strong>
              {' · '}
              {seconds(setup.seconds)} · Est. token cost{' '}
              {dollars(setup.costUsd, 6)}
            </p>
            <div className="tour-answer">
              <MarkdownText text={setup.text} />
            </div>
          </section>
        ))}
      </div>
      <p className="tour-caption">
        {invoice.caseId} · {invoice.model} · Independent attempts, automated
        checks only. Estimated token costs use {invoice.basis}.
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
      <InvoiceLink />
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
  const routingLink = routerHref(agent.id)
  if (!comparison)
    return (
      <section className="tour-panel">
        <h2>No matched comparison for {agent.label}</h2>
        <p>
          The tour has one evaluation for this agent, but no second setup tested
          on the same cases.
        </p>
        <a className="tour-action" href={routerHref(support)}>
          Open a separate example: Customer Support{' '}
          <ArrowRight size={16} aria-hidden="true" />
        </a>
      </section>
    )
  const unique = ['agent', 'example', 'case', 'repeat'].every(
    (key) => query.getAll(key).length <= 1,
  )
  const isInvoice =
    unique && query.get('example') === 'invoice' && agent.id === invoice.agent
  const isRouter = unique && !query.has('example')
  const link = `${routingLink}&case=${comparison.caseId}`
  const repeat = query.get('repeat')
  if (!query.has('case') && repeat === null) {
    if (isInvoice) return <InvoiceSummary routingLink={routingLink} />
    if (isRouter) return <Summary comparison={comparison} link={link} />
  }
  const invoiceFound =
    isInvoice &&
    query.get('case') === invoice.caseId &&
    repeat === String(invoice.repeat)
  const routerFound =
    isRouter &&
    query.get('case') === comparison.caseId &&
    comparison.setups.every((setup) =>
      setup.attempts.some((attempt) => String(attempt.repeat) === repeat),
    )
  return (
    <>
      <a className="tour-back" href={isInvoice ? invoiceHref : routingLink}>
        <ArrowLeft size={16} aria-hidden="true" /> Back to comparison
      </a>
      {invoiceFound ? (
        <InvoiceEvidence />
      ) : routerFound ? (
        <Evidence comparison={comparison} link={link} repeat={Number(repeat)} />
      ) : (
        <p role="status">
          The linked example, case or repeat is not in this recording.
        </p>
      )}
    </>
  )
}
