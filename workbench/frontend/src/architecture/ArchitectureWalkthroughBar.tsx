import { X } from 'lucide-react'
import {
  GUIDED_WALKTHROUGHS,
  type SimulatedWalkthrough,
} from './troubleshooting'

export type ArchitectureWalkthroughBarProps = {
  isSimulatedTrace: boolean
  activeWalkthrough: SimulatedWalkthrough | null
  onSelectWalkthrough: (walkthrough: SimulatedWalkthrough) => void
  onExitWalkthrough: () => void
}

export function ArchitectureWalkthroughBar({
  isSimulatedTrace,
  activeWalkthrough,
  onSelectWalkthrough,
  onExitWalkthrough,
}: ArchitectureWalkthroughBarProps) {
  return (
    <section
      className={
        isSimulatedTrace
          ? 'arch-walkthrough-bar is-simulating'
          : 'arch-walkthrough-bar'
      }
      aria-label="Guided fault and flow walkthroughs"
    >
      <span className="arch-walkthrough-label">Walkthroughs</span>
      <div
        className="arch-walkthrough-list"
        role="group"
        aria-label="Interactive fault and flow walkthroughs"
      >
        {GUIDED_WALKTHROUGHS.map((wt) => {
          const isPicked = isSimulatedTrace && activeWalkthrough?.id === wt.id
          return (
            <button
              key={wt.id}
              type="button"
              className={
                isPicked
                  ? 'arch-walkthrough-btn is-selected'
                  : 'arch-walkthrough-btn'
              }
              data-health={wt.tone}
              aria-pressed={isPicked}
              title={wt.shortSummary}
              onClick={() => onSelectWalkthrough(wt)}
            >
              <span
                className="arch-service-dot"
                data-health={wt.tone}
                aria-hidden="true"
              />
              <span>{wt.label}</span>
            </button>
          )
        })}
      </div>
      {isSimulatedTrace && (
        <div className="arch-sim-controls">
          <span className="arch-sim-badge">Simulated walkthrough</span>
          <button
            type="button"
            className="arch-btn arch-btn-ghost"
            onClick={onExitWalkthrough}
          >
            <X size={12} aria-hidden="true" />
            <span>Return to live</span>
          </button>
        </div>
      )}
    </section>
  )
}
