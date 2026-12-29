import { useEffect, useRef } from 'react'
import { foundryAgentUrl } from '../foundry-links'
import { viewHashes } from '../navigation'
import {
  improvementsFor,
  optimizerTasks,
  type BenchmarkEvidence,
  type Improvement,
  type SubmittedQuestion,
} from './benchmark-evidence'

export function BenchmarkImprove({
  evidence,
  questions,
  onDesign,
  foundryPortal,
  foundryAgent,
}: {
  evidence: BenchmarkEvidence | null
  questions: SubmittedQuestion[]
  onDesign?: (findings: Improvement[]) => void
  foundryPortal?: string | null
  foundryAgent?: string
}) {
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    heading.current?.focus({ preventScroll: true })
  }, [])
  const findings = evidence ? improvementsFor(evidence) : []
  const tasks = evidence ? optimizerTasks(evidence, questions) : []
  const designFindings = findings.filter(
    ({ destination }) => destination === 'design',
  )
  const foundryInstructions = foundryAgentUrl(foundryPortal, foundryAgent)
  const download = () => {
    const jsonl = tasks.map((task) => JSON.stringify(task)).join('\n') + '\n'
    const url = URL.createObjectURL(
      new Blob([jsonl], { type: 'application/x-ndjson' }),
    )
    const link = document.createElement('a')
    link.href = url
    link.download = 'benchmark-optimizer-tasks.jsonl'
    link.click()
    setTimeout(() => URL.revokeObjectURL(url), 0)
  }
  return (
    <main className="secondary-view benchmark-page">
      <div className="benchmark-width">
        <h1 tabIndex={-1} ref={heading}>
          Improve from evidence
        </h1>
        <p className="benchmark-lede">
          Use the results to decide what to investigate and retest, not whether
          to ship.
        </p>
        {!evidence ? (
          <section className="benchmark-upcoming">
            <h2>No report selected</h2>
            <p>
              Open a run or recorded scorecard in Analyze, then return here.
            </p>
            <a className="benchmark-action" href={viewHashes.experiments}>
              Open Analyze
            </a>
          </section>
        ) : (
          <>
            {!findings.length && (
              <p className="benchmark-upcoming">
                This report has no measured findings that support a specific
                change.
              </p>
            )}
            {findings.map((finding) => (
              <section className="benchmark-upcoming" key={finding.title}>
                <h2>{finding.title}</h2>
                <p>
                  <strong>Evidence:</strong> {finding.evidence}
                </p>
                <p>
                  <strong>Next step:</strong> {finding.action}
                </p>
                {!!finding.cases?.length && (
                  <details>
                    <summary>Cases from the report</summary>
                    <ul>
                      {finding.cases.map((item) => (
                        <li key={item}>{item}</li>
                      ))}
                    </ul>
                  </details>
                )}
                <div className="benchmark-controls">
                  {finding.destination === 'design' && onDesign && (
                    <button
                      className="eval-secondary"
                      onClick={() => onDesign(designFindings)}
                    >
                      Open Agent Designer with findings
                    </button>
                  )}
                  {finding.destination === 'design' && foundryPortal && (
                    <a
                      href={foundryInstructions ?? foundryPortal}
                      target="_blank"
                      rel="noreferrer"
                    >
                      {foundryInstructions
                        ? 'Review instructions in Foundry'
                        : 'Open Foundry'}
                    </a>
                  )}
                  {finding.destination === 'configuration' && (
                    <a href={viewHashes.configure}>Review test configuration</a>
                  )}
                </div>
              </section>
            ))}
            {tasks.length > 0 && (
              <section className="benchmark-upcoming">
                <h2>Optimization dataset</h2>
                <p>
                  Download {tasks.length} failed custom checks with their
                  original question and expected point. The file may contain
                  sensitive text. This saves to your device and does not start
                  optimization or send anything to Foundry.
                </p>
                <div className="benchmark-controls">
                  <button className="eval-secondary" onClick={download}>
                    Download optimizer JSONL
                  </button>
                </div>
              </section>
            )}
          </>
        )}
      </div>
    </main>
  )
}
