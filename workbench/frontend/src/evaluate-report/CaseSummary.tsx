import type { ExperimentResult } from '../experiments'
import { runBreakdown } from './case-summary'
import { ChartCard, StackedBar } from './charts'

// The visual summary above the cases list. Reply times are in the page's own Reply time chart.
export function CaseSummary({ result }: { result: ExperimentResult | null }) {
  const runs = runBreakdown(result)
  if (!runs) return null
  return (
    <div className="ev-charts ev-case-summary">
      <ChartCard
        title="Results of every question"
        hint={`${runs.total.toLocaleString('en-US')} ${runs.total === 1 ? 'attempt' : 'attempts'}, counting every repeat`}
      >
        <StackedBar
          label="Results of every question asked"
          segments={[
            {
              key: 'passed',
              label: 'Passed',
              value: runs.passed,
              tone: 'green',
            },
            {
              key: 'failed',
              label: 'Did not pass',
              value: runs.failed,
              tone: 'red',
            },
            {
              key: 'blocked',
              label: 'Blocked by content filter',
              value: runs.blocked,
              tone: 'amber',
            },
            {
              key: 'errored',
              // Older reports, without outcome counts, count errors in the pass rate.
              label: result?.outcome_counts
                ? 'No answer (error, not scored)'
                : 'No answer (error)',
              value: runs.errored,
              tone: 'violet',
            },
          ]}
        />
      </ChartCard>
    </div>
  )
}
