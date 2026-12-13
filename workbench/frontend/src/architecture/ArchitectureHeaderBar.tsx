import {
  Check,
  CheckCircle2,
  ExternalLink,
  FileText,
  Moon,
  Pause,
  Play,
  RefreshCw,
  RotateCcw,
  SkipForward,
  Sun,
  TriangleAlert,
  Zap,
} from 'lucide-react'
import {
  effectiveCheckedAtMs,
  type DependencyHealthSnapshot,
} from '../dependency-health'
import { AZURE_ICONS } from './icons'
import { resolveLabSelectedNode, type PlaybackSpeed } from './topology'
import type { LiveHealthOverview } from './troubleshooting'

function formatCheckedTime(value: number): string {
  return new Date(value).toLocaleTimeString([], {
    hour: '2-digit',
    minute: '2-digit',
  })
}

export type ArchitectureHeaderBarProps = {
  isLab: boolean
  autoRouteEnabled?: boolean
  health: DependencyHealthSnapshot | null
  liveOverview: LiveHealthOverview | null
  selectedNode: string
  hasActiveDiagnosis: boolean
  reportCopied: boolean
  safeObsUrl: string | null
  playing: boolean
  speed: PlaybackSpeed
  theme: 'light' | 'dark'
  repoUrl: string
  onRefreshHealth?: () => void
  onReplayWave: () => void
  onCopyDiagnosticReport: () => void
  onSelectNode: (nodeId: string) => void
  onTogglePlay: () => void
  onStep: () => void
  onCycleSpeed: () => void
  onBurst: () => void
  onToggleTheme?: () => void
}

export function ArchitectureHeaderBar({
  isLab,
  autoRouteEnabled,
  health,
  liveOverview,
  selectedNode,
  hasActiveDiagnosis,
  reportCopied,
  safeObsUrl,
  playing,
  speed,
  theme,
  repoUrl,
  onRefreshHealth,
  onReplayWave,
  onCopyDiagnosticReport,
  onSelectNode,
  onTogglePlay,
  onStep,
  onCycleSpeed,
  onBurst,
  onToggleTheme,
}: ArchitectureHeaderBarProps) {
  return (
    <>
      <header className={isLab ? 'arch-topbar is-lab-bar' : 'arch-topbar'}>
        {isLab ? (
          <>
            <div className="arch-lab-bar-lead">
              <h1 className="arch-brand-title">Live Troubleshooting Map</h1>
              {autoRouteEnabled !== undefined && (
                <span
                  className={
                    autoRouteEnabled
                      ? 'arch-lab-status is-auto'
                      : 'arch-lab-status'
                  }
                  title="Live routing pattern active in this Lab instance."
                >
                  {autoRouteEnabled
                    ? 'Auto-Route active in this Lab'
                    : 'Coordinator mode in this Lab'}
                </span>
              )}
              {effectiveCheckedAtMs(health) ? (
                <span className="arch-live-time">
                  Checked {formatCheckedTime(effectiveCheckedAtMs(health)!)}
                  {health?.data?.probedLive ? ' · live' : ''}
                </span>
              ) : null}
            </div>
            <div
              className="arch-controls"
              role="toolbar"
              aria-label="Troubleshooting actions"
            >
              {onRefreshHealth && (
                <button
                  type="button"
                  className="arch-btn"
                  disabled={health?.loading === true}
                  onClick={onRefreshHealth}
                >
                  <RefreshCw size={12} aria-hidden="true" />
                  <span>
                    {health?.loading ? 'Checking...' : 'Run live check'}
                  </span>
                </button>
              )}
              {hasActiveDiagnosis && (
                <button
                  type="button"
                  className="arch-btn arch-btn-replay"
                  title="Replay animated packet wave across traced hops"
                  onClick={onReplayWave}
                >
                  <RotateCcw size={12} aria-hidden="true" />
                  <span>Replay wave</span>
                </button>
              )}
              <button
                type="button"
                className={reportCopied ? 'arch-btn is-copied' : 'arch-btn'}
                title="Copy sanitized Markdown diagnostic report (zero PII or prompt text)"
                onClick={onCopyDiagnosticReport}
              >
                {reportCopied ? (
                  <Check size={12} aria-hidden="true" />
                ) : (
                  <FileText size={12} aria-hidden="true" />
                )}
                <span>
                  {reportCopied ? 'Copied' : 'Copy diagnostic report'}
                </span>
              </button>
              {safeObsUrl && (
                <a
                  className="arch-btn arch-btn-obs"
                  href={safeObsUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  <span>Open Observatory</span>
                  <ExternalLink size={12} aria-hidden="true" />
                </a>
              )}
              <span className="arch-sr-only" aria-live="polite">
                {reportCopied ? 'Diagnostic report copied to clipboard.' : ''}
              </span>
            </div>
          </>
        ) : (
          <>
            <div className="arch-brand">
              <div className="arch-brand-mark">
                <img
                  src={AZURE_ICONS['virtual-network']}
                  alt=""
                  aria-hidden="true"
                />
              </div>
              <div className="arch-brand-copy">
                <div className="arch-brand-title-row">
                  <h1 className="arch-brand-title">
                    Azure Infrastructure &amp; Traffic Flow
                  </h1>
                </div>
                <div className="arch-brand-sub">
                  <span className="arch-posture-dot" aria-hidden="true" />
                  <span>
                    Public PaaS: <strong>Disabled</strong>
                  </span>
                  <span aria-hidden="true">·</span>
                  <span>Keyless Entra RBAC</span>
                  <span aria-hidden="true">·</span>
                  <span>12 Private DNS Zones</span>
                </div>
              </div>
            </div>

            <div
              className="arch-controls"
              role="toolbar"
              aria-label="Flow controls"
            >
              <button
                type="button"
                className={playing ? 'arch-btn is-active' : 'arch-btn'}
                aria-pressed={playing}
                title={
                  playing ? 'Pause animation (Space)' : 'Play animation (Space)'
                }
                onClick={onTogglePlay}
              >
                {playing ? (
                  <Pause size={13} aria-hidden="true" />
                ) : (
                  <Play size={13} aria-hidden="true" />
                )}
                <span>{playing ? 'Pause' : 'Play'}</span>
              </button>

              <button
                type="button"
                className="arch-btn"
                title="Advance to next hop (Right Arrow)"
                onClick={onStep}
              >
                <SkipForward size={13} aria-hidden="true" />
                <span>Step</span>
              </button>

              <button
                type="button"
                className="arch-btn"
                aria-label={`Animation speed ${speed.toFixed(1)}x. Click to cycle.`}
                title="Cycle animation speed"
                onClick={onCycleSpeed}
              >
                {speed.toFixed(1)}×
              </button>

              <button
                type="button"
                className="arch-btn arch-btn-burst"
                title="Fire a live packet wave across all active conduits"
                onClick={onBurst}
              >
                <Zap size={13} aria-hidden="true" />
                <span>Burst</span>
              </button>

              {onToggleTheme && (
                <button
                  type="button"
                  className="arch-btn"
                  aria-label={`Switch to ${theme === 'dark' ? 'light' : 'dark'} theme`}
                  title="Toggle Dark / Light Blueprint"
                  onClick={onToggleTheme}
                >
                  {theme === 'dark' ? (
                    <Sun size={13} aria-hidden="true" />
                  ) : (
                    <Moon size={13} aria-hidden="true" />
                  )}
                  <span>{theme === 'dark' ? 'Light' : 'Dark'}</span>
                </button>
              )}

              <a
                className="arch-btn arch-btn-repo"
                href={repoUrl}
                target="_blank"
                rel="noreferrer"
              >
                <span>GitHub Repo</span>
                <ExternalLink size={12} aria-hidden="true" />
              </a>
            </div>
          </>
        )}
      </header>

      {isLab && liveOverview && (
        <section
          className="arch-live-bar"
          aria-label="Live service health"
          data-health={liveOverview.status}
        >
          <div className="arch-live-summary">
            <span className="arch-live-pill" data-health={liveOverview.status}>
              {liveOverview.status === 'error' ||
              liveOverview.status === 'warning' ? (
                <TriangleAlert size={13} aria-hidden="true" />
              ) : (
                <CheckCircle2 size={13} aria-hidden="true" />
              )}
              <span>{liveOverview.label}</span>
            </span>
            <div
              className="arch-live-services"
              role="group"
              aria-label="Live service probes"
            >
              {liveOverview.services.map((service) => (
                <button
                  key={service.id}
                  type="button"
                  className={
                    selectedNode === service.nodeId
                      ? 'arch-service-chip is-selected'
                      : 'arch-service-chip'
                  }
                  data-health={service.status}
                  onClick={() =>
                    onSelectNode(resolveLabSelectedNode(service.nodeId))
                  }
                  title={`Inspect ${service.name} (${service.statusLabel})`}
                >
                  <span
                    className="arch-service-dot"
                    data-health={service.status}
                    aria-hidden="true"
                  />
                  <span>{service.name}</span>
                  <small>{service.statusLabel}</small>
                </button>
              ))}
            </div>
          </div>
        </section>
      )}
    </>
  )
}
