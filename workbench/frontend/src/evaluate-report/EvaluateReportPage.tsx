import { useEffect, useState } from 'react'
import type { BenchmarkEvidence } from '../benchmarks/benchmark-evidence'
import { reportAgents } from '../experiments'
import { crumbs, viewHashes } from '../navigation'
import {
  useExperiments,
  type ReportList as ReportListSource,
} from '../experiments-client'
import { ReportList } from './ReportList'
import { CLI_ORIGIN_NOTE, servedOrigin } from './report-model'
import { Scorecard } from './Scorecard'

function Skeleton({ label }: { label: string }) {
  return (
    <div className="ev-skeleton" aria-busy="true" aria-label={label}>
      <span className="ev-skeleton-line ev-skeleton-wide" />
      <span className="ev-skeleton-line" />
      <div className="ev-skeleton-tiles">
        <span className="ev-skeleton-block" />
        <span className="ev-skeleton-block" />
        <span className="ev-skeleton-block" />
      </div>
      <span className="ev-skeleton-line ev-skeleton-wide" />
      <span className="ev-skeleton-line" />
    </div>
  )
}

// The Experiments page: pick a report, then read the scorecard of the agent it tested.
export function EvaluateReportPage({
  list,
  requestedReport = '',
  requestedAgent = '',
  requestedSetup = '',
  agentLabels = {},
  onEvidence,
}: {
  list: ReportListSource
  requestedReport?: string
  requestedAgent?: string
  requestedSetup?: string
  // Display names for agent slugs; a slug with no name is shown as it is.
  agentLabels?: Record<string, string>
  onEvidence?: (evidence: BenchmarkEvidence | null) => void
}) {
  const [pickedAgent, setPickedAgent] = useState(requestedAgent)
  const [pickedSetup, setPickedSetup] = useState(requestedSetup)
  const agents = reportAgents(list.reports ?? [])
  const agent = agents.includes(pickedAgent) ? pickedAgent : ''
  const experiments = useExperiments(list, requestedReport, agent)
  const { reports, visible, listError, selectedId, report, reportError } =
    experiments
  const origin = report ? servedOrigin(report) : 'reference'
  useEffect(() => {
    onEvidence?.(report ? { report, setupId: pickedSetup, origin } : null)
  }, [report, pickedSetup, origin, onEvidence])
  const problem = listError || reportError
  const loadingList = !listError && !reports
  const empty = !listError && !!reports && reports.length === 0
  const announcement = problem
    ? ''
    : loadingList || (!!reports?.length && !report)
      ? 'Loading reports'
      : report
        ? `Showing the scorecard for ${report.title}`
        : 'No reports yet'

  return (
    <main className="secondary-view experiments-view ev-page">
      <div className="section-heading">
        <h1>{crumbs.experiments[1]}</h1>
        <p>
          See how an agent performs on a saved test set: quality, speed and
          cost, and the cases it did not pass.
        </p>
      </div>
      <p role="status" className="visually-hidden">
        {announcement}
      </p>
      {problem ? (
        <div role="alert" className="ev-problem">
          <p>{problem}</p>
          <button
            type="button"
            className="ev-button"
            onClick={experiments.retry}
          >
            Try again
          </button>
        </div>
      ) : loadingList ? (
        <Skeleton label="Loading reports" />
      ) : empty ? (
        <div className="ev-empty">
          <h2>No evaluation reports yet</h2>
          <p>
            Reports appear here once an agent has been evaluated on a saved test
            set, when reference reports are added to the Lab image, or when the
            Lab reads a folder of command-line Quick Check reports.
          </p>
          <a className="benchmark-action" href={viewHashes.configure}>
            Set up a Benchmark
          </a>
        </div>
      ) : (
        <div className="ev-layout">
          <ReportList
            reports={visible}
            total={reports?.length ?? 0}
            selectedId={selectedId}
            onSelect={(id) => {
              setPickedSetup('')
              experiments.select(id)
            }}
            agents={agents}
            agent={agent}
            onAgent={setPickedAgent}
            agentLabels={agentLabels}
          />
          <div className="ev-main">
            {report ? (
              <Scorecard
                key={report.experiment_id}
                report={report}
                setupId={pickedSetup}
                origin={origin}
                originNote={origin === 'cli' ? CLI_ORIGIN_NOTE : undefined}
                agentLabels={agentLabels}
                onSetup={setPickedSetup}
              />
            ) : (
              <Skeleton label="Loading the report" />
            )}
          </div>
        </div>
      )}
    </main>
  )
}
