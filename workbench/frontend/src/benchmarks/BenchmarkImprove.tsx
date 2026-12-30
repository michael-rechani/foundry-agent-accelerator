import { useEffect, useRef, useState } from 'react'
import type { RunSuite } from '../evaluate'
import { foundryAgentUrl } from '../foundry-links'
import { agentDisplayName } from '../agent-names'
import { caseHash, viewHashes } from '../navigation'
import { subjectOf } from '../evaluate-report/report-model'
import { CaseId } from '../evaluate-report/CaseId'
import { getSuite } from './suites'
import {
  failingCases,
  improvementsFor,
  wordsByCase,
  optimizerTasks,
  type BenchmarkEvidence,
  type Improvement,
  type FailingCase,
  type SubmittedQuestion,
} from './benchmark-evidence'

// The saved suite's words to find, in case order, when the run asked a suite by reference.
function useSuitePoints(suite: RunSuite | undefined) {
  const [points, setPoints] = useState<{ key: string; points: string[] }>()
  const key = suite ? `${suite.id}@${suite.version}#${suite.fingerprint}` : ''
  useEffect(() => {
    if (!suite) return
    const abort = new AbortController()
    void getSuite(suite, abort.signal)
      .then((found) => {
        // A different fingerprint is not the suite that ran, so its words are not shown.
        if (!abort.signal.aborted && found.fingerprint === suite.fingerprint)
          setPoints({
            key,
            points: found.cases.map((item) => item.outputs.expected_point),
          })
      })
      .catch(() => {})
    return () => abort.abort()
    // The key names the suite version, so an equal reference doesn't fetch it again.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key])
  return points?.key === key ? points.points : []
}

function CaseName({ item }: { item: FailingCase }) {
  return (
    <>
      <CaseId id={item.caseId} />
      {item.repeat !== null && <> · repeat {item.repeat}</>}
    </>
  )
}

function FailingCaseList({
  cases,
  linked,
}: {
  cases: FailingCase[]
  linked: boolean
}) {
  return (
    <ul
      className="benchmark-failing-cases"
      aria-label="Cases that did not pass"
    >
      {cases.map((item) => (
        <li key={`${item.caseId}:${item.repeat ?? ''}`}>
          {linked ? (
            <a href={caseHash(item.caseId, item.repeat)}>
              <CaseName item={item} />
            </a>
          ) : (
            <CaseName item={item} />
          )}
          <span>
            {' '}
            ·{' '}
            {item.checks.length
              ? `Failed: ${item.checks.join(', ')}`
              : item.outcome}
          </span>
          {item.answerContains && (
            <p className="benchmark-failing-words">
              {item.missing ? (
                <>
                  Words not found: “{item.missing}”. The answer must contain
                  these exact words, in any letter case.
                </>
              ) : (
                'The answer did not contain the words to find.'
              )}
            </p>
          )}
        </li>
      ))}
    </ul>
  )
}

export function BenchmarkImprove({
  evidence,
  questions,
  onDesign,
  foundryPortal,
  foundryAgent,
  suite,
  fromCompare = false,
}: {
  evidence: BenchmarkEvidence | null
  questions: SubmittedQuestion[]
  // The saved suite the Lab run asked, so failed "Answer contains" checks can show their words.
  suite?: RunSuite
  onDesign?: (findings: Improvement[]) => void
  foundryPortal?: string | null
  foundryAgent?: string
  // The evidence is a comparison's chosen run, whose cases open in Compare and not in Results.
  fromCompare?: boolean
}) {
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    heading.current?.focus({ preventScroll: true })
  }, [])
  const findings = evidence ? improvementsFor(evidence) : []
  const tasks = evidence ? optimizerTasks(evidence, questions) : []
  const suitePoints = useSuitePoints(
    evidence?.origin === 'lab' && !questions.length ? suite : undefined,
  )
  const failing = evidence
    ? failingCases(
        evidence,
        wordsByCase(
          questions.length
            ? questions.map(({ expectedPoint }) => expectedPoint)
            : suitePoints,
        ),
      )
    : []
  const subject = evidence && subjectOf(evidence.report, evidence.setupId)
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
              Open a run or recorded scorecard in Results, then return here. If
              you have no results yet, start with a Benchmark.
            </p>
            <div className="benchmark-controls">
              <a className="benchmark-action" href={viewHashes.experiments}>
                Open Results
              </a>
              <a className="benchmark-action" href={viewHashes.configure}>
                Set up a Benchmark
              </a>
            </div>
          </section>
        ) : (
          <>
            {fromCompare && (
              <p className="benchmark-from-compare">
                From your comparison:{' '}
                <strong>{agentDisplayName(subject?.setup.label ?? '')}</strong>{' '}
                against {agentDisplayName(subject?.reference.label ?? '')}.{' '}
                <a href={viewHashes.compare}>Back to Compare</a>
              </p>
            )}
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
                {!!finding.cases?.length &&
                  (failing.length ? (
                    <>
                      <p className="benchmark-quiet">
                        {fromCompare
                          ? 'Open these cases from the Table view in Compare to see both runs.'
                          : 'Open a case to see its evidence in the Results heatmap.'}
                      </p>
                      <FailingCaseList cases={failing} linked={!fromCompare} />
                    </>
                  ) : (
                    <details>
                      <summary>Cases from the report</summary>
                      <ul>
                        {finding.cases.map((item) => (
                          <li key={item}>{item}</li>
                        ))}
                      </ul>
                    </details>
                  ))}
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
