import { useState } from 'react'
import type { ExperimentReport } from '../experiments'
import type { RunQuality } from '../quality-scores'
import { Scorecard } from './Scorecard'

// The report of a run made in this Lab, with the same scorecard as a reference report.
export function LabRunReport({
  report,
  agentLabels,
  keptTextRunId,
  quality,
}: {
  report: ExperimentReport
  agentLabels?: Record<string, string>
  // Set only for a run whose owner kept its text; the Lab still serves the text to that owner alone.
  keptTextRunId?: string
  // The run's quality pass and its spend, when it asked for quality scores.
  quality?: RunQuality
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
      keptTextRunId={keptTextRunId}
      quality={quality}
    />
  )
}
