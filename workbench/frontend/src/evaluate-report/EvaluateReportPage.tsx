import { useState } from 'react'
import { reportAgents } from '../experiments'
import {
  useExperiments,
  type ReportList as ReportListSource,
} from '../experiments-client'
import { ReportList } from './ReportList'
import { subjectOf, summaryOrigin } from './report-model'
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

// The Evaluate page: pick a report, then read the scorecard of the agent it tested.
export function EvaluateReportPage({
  list,
  requestedReport = '',
  requestedAgent = '',
  agentLabels = {},
}: {
  list: ReportListSource
  requestedReport?: string
  requestedAgent?: string
  // Display names for agent slugs; a slug with no name is shown as it is.
  agentLabels?: Record<string, string>
}) {
  const [pickedAgent, setPickedAgent] = useState(requestedAgent)
  const [pickedSetup, setPickedSetup] = useState('')
  const agents = reportAgents(list.reports ?? [])
  const agent = agents.includes(pickedAgent) ? pickedAgent : ''
  const experiments = useExperiments(list, requestedReport, agent)
  const { reports, visible, listError, selectedId, report, reportError } =
    experiments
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
  const origin = summaryOrigin(visible.find((item) => item.id === selectedId))

  return (
    <main className="secondary-view experiments-view ev-page">
      <div className="section-heading">
        <h1>Evaluate</h1>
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
            set, or when reference reports are added to the Lab image.
          </p>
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
                subject={subjectOf(report, pickedSetup)}
                origin={origin}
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
