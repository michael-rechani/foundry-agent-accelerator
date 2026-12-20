import { useState } from 'react'
import type { ExperimentReport } from '../experiments'
import { Scorecard } from './Scorecard'

// The report of a run made in this Lab, with the same scorecard as a reference report.
export function LabRunReport({
  report,
  agentLabels,
}: {
  report: ExperimentReport
  agentLabels?: Record<string, string>
}) {
  const [setupId, setSetupId] = useState('')
  return (
    <Scorecard
      key={report.experiment_id}
      report={report}
      setupId={setupId}
      origin="lab"
      originNote="Saved in this Lab. It is not one of the reference reports."
      agentLabels={agentLabels}
      onSetup={setSetupId}
    />
  )
}
