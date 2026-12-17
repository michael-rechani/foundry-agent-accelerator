import { ChevronDown } from 'lucide-react'
import { useState } from 'react'
import { slowestSpecialist, type Measurement } from '../performance-stats'
import type { McpCapability, WebSearchCapability } from '../workspace-config'
import { AZURE_ICONS } from './icons'
import type { NodeDef } from './topology'
import {
  SLOW_TRIAGE_MS,
  isFoundryAgentSlow,
  type NodeDiagnostic,
  type NodeRequestMatch,
  type RequestDiagnosis,
  type SimulatedWalkthrough,
} from './troubleshooting'

export type ArchitectureInspectorProps = {
  isLab: boolean
  inspectedNode: NodeDef
  inspectedDiagnostic: NodeDiagnostic | null
  mcpConfig?: McpCapability
  webSearchConfig?: WebSearchCapability
  activeDiagnosis: RequestDiagnosis | null
  activeMeasurement: Measurement | null
  activeWalkthrough: SimulatedWalkthrough | null
  isSimulatedTrace: boolean
  requestsForInspectedNode: NodeRequestMatch[]
  selectedMeasurementId: string | null
  onInspectRequest: (measurement: Measurement) => void
}

function runtimeConfigSpecs(
  nodeId: string,
  mcpConfig?: McpCapability,
  webSearchConfig?: WebSearchCapability,
): [string, string][] {
  const extra: [string, string][] = []
  if ((nodeId === 'search' || nodeId === 'aca') && mcpConfig) {
    const general = mcpConfig.knowledge_tiers?.general
    const restricted = mcpConfig.knowledge_tiers?.restricted
    const generalIndex =
      general?.index ?? mcpConfig.search_index ?? 'policy-guidance'
    extra.push([
      'Internal tier',
      `${generalIndex} (Support, Purchasing, Finance)`,
    ])
    if (restricted?.configured && restricted.index) {
      extra.push([
        'Restricted tier',
        `${restricted.index} (Finance & Billing only)`,
      ])
    } else if (mcpConfig.restricted_search_index) {
      extra.push([
        'Restricted tier',
        `${mcpConfig.restricted_search_index} (Finance & Billing only)`,
      ])
    } else {
      extra.push([
        'Restricted tier',
        'Curated fallback (Finance & Billing only)',
      ])
    }
  }
  if (nodeId === 'workers' && webSearchConfig) {
    if (webSearchConfig.document_assistant_enabled) {
      const scope = webSearchConfig.allowed_domains.length
        ? `allowlisted: ${webSearchConfig.allowed_domains.join(', ')}`
        : 'public web (unrestricted domains)'
      extra.push(['Document Assistant web', `Enabled (${scope})`])
    } else {
      extra.push(['Document Assistant web', 'Disabled (isolated prompt agent)'])
    }
  }
  return extra
}

export function ArchitectureInspector({
  isLab,
  inspectedNode,
  inspectedDiagnostic,
  mcpConfig,
  webSearchConfig,
  activeDiagnosis,
  activeMeasurement,
  activeWalkthrough,
  isSimulatedTrace,
  requestsForInspectedNode,
  selectedMeasurementId,
  onInspectRequest,
}: ArchitectureInspectorProps) {
  const [specsOverride, setSpecsOverride] = useState<{
    key: string
    open: boolean
  } | null>(null)

  const hasActionableDiagnostic = Boolean(
    activeDiagnosis ||
    inspectedDiagnostic?.status === 'error' ||
    inspectedDiagnostic?.status === 'warning',
  )
  const specsContextKey = `${inspectedNode.id}:${hasActionableDiagnostic ? '1' : '0'}:${activeMeasurement?.id ?? ''}`
  const specsOpen =
    specsOverride?.key === specsContextKey
      ? specsOverride.open
      : !hasActionableDiagnostic
  const combinedSpecs: [string, string][] = [
    ...runtimeConfigSpecs(inspectedNode.id, mcpConfig, webSearchConfig),
    ...Object.entries(inspectedNode.specs),
  ]

  return (
    <section
      className="arch-panel"
      aria-label="Component inspector"
      aria-live="polite"
    >
      <div className="arch-panel-head">
        <h2 className="arch-panel-title">Component Inspector</h2>
        <span className="arch-orient-tag">Click or Enter node</span>
      </div>
      <div className="arch-inspector-head">
        <div className="arch-inspector-icon">
          <img src={AZURE_ICONS[inspectedNode.icon]} alt={inspectedNode.name} />
        </div>
        <div>
          <h3 className="arch-inspector-name">{inspectedNode.name}</h3>
          <div className="arch-inspector-role">
            {inspectedNode.sub} · {inspectedNode.cidr}
          </div>
        </div>
      </div>
      {inspectedDiagnostic && (
        <div className="arch-diag-box" data-health={inspectedDiagnostic.status}>
          <div className="arch-diag-head">
            <span
              className="arch-service-dot"
              data-health={inspectedDiagnostic.status}
              aria-hidden="true"
            />
            <strong>{inspectedDiagnostic.statusLabel}</strong>
            <span
              className="arch-diag-probe-tag"
              data-probe-kind={inspectedDiagnostic.probeKind}
            >
              {inspectedDiagnostic.probeLabel}
            </span>
          </div>
          {inspectedDiagnostic.probeMeta && (
            <div className="arch-diag-meta">
              {inspectedDiagnostic.probeMeta}
            </div>
          )}
          <p className="arch-diag-summary">{inspectedDiagnostic.summary}</p>
          {activeMeasurement?.timings && (
            <div
              className="arch-timing-breakdown"
              aria-label="Turn stage timings"
            >
              <div className="arch-timing-head">
                <span>
                  {isSimulatedTrace ? 'Simulated turn timings' : 'Turn timings'}
                </span>
                <span>
                  {(activeMeasurement.timings.totalMs / 1000).toFixed(1)}s total
                </span>
              </div>
              <ul className="arch-probe-list arch-timing-list">
                {activeMeasurement.timings.triageMs !== undefined && (
                  <li
                    className="arch-probe-row"
                    data-health={
                      activeMeasurement.timings.triageMs >= SLOW_TRIAGE_MS &&
                      activeMeasurement.timings.triageMs >=
                        activeMeasurement.timings.totalMs / 2
                        ? 'warning'
                        : 'healthy'
                    }
                  >
                    <span
                      className="arch-service-dot"
                      data-health={
                        activeMeasurement.timings.triageMs >= SLOW_TRIAGE_MS &&
                        activeMeasurement.timings.triageMs >=
                          activeMeasurement.timings.totalMs / 2
                          ? 'warning'
                          : 'healthy'
                      }
                      aria-hidden="true"
                    />
                    <span className="arch-probe-name">Triage</span>
                    <span className="arch-probe-detail">
                      {(activeMeasurement.timings.triageMs / 1000).toFixed(1)}s
                      · {Math.round(activeMeasurement.timings.triageMs)}ms
                    </span>
                  </li>
                )}
                {activeMeasurement.timings.specialistMs !== undefined && (
                  <li
                    className="arch-probe-row"
                    data-health={
                      activeDiagnosis?.badge === 'SLOW' &&
                      activeDiagnosis.faultNodeId !== 'triage'
                        ? 'warning'
                        : 'healthy'
                    }
                  >
                    <span
                      className="arch-service-dot"
                      data-health={
                        activeDiagnosis?.badge === 'SLOW' &&
                        activeDiagnosis.faultNodeId !== 'triage'
                          ? 'warning'
                          : 'healthy'
                      }
                      aria-hidden="true"
                    />
                    <span className="arch-probe-name">
                      {(activeMeasurement.timings.specialists?.length ?? 0) > 1
                        ? 'Specialists'
                        : 'Specialist'}
                    </span>
                    <span className="arch-probe-detail">
                      {(activeMeasurement.timings.specialistMs / 1000).toFixed(
                        1,
                      )}
                      s · {Math.round(activeMeasurement.timings.specialistMs)}ms
                    </span>
                  </li>
                )}
                {isSimulatedTrace &&
                  activeWalkthrough?.toolMs !== undefined && (
                    <li className="arch-probe-row" data-health="healthy">
                      <span
                        className="arch-service-dot"
                        data-health="healthy"
                        aria-hidden="true"
                      />
                      <span className="arch-probe-name">MCP tools</span>
                      <span className="arch-probe-detail">
                        {Math.round(activeWalkthrough.toolMs)}ms
                        {activeWalkthrough.toolNames?.length
                          ? ` · ${activeWalkthrough.toolNames.length} checks`
                          : ''}
                      </span>
                    </li>
                  )}
                {activeMeasurement.timings.specialists?.map((branch) => {
                  const slowest = slowestSpecialist(activeMeasurement.timings)
                  const isSlowest =
                    (activeMeasurement.timings?.specialists?.length ?? 0) > 1 &&
                    slowest?.id === branch.id
                  const branchHealth =
                    branch.status === 'failed'
                      ? 'error'
                      : branch.status === 'incomplete' ||
                          (isSlowest && activeDiagnosis?.badge === 'SLOW')
                        ? 'warning'
                        : 'healthy'
                  return (
                    <li
                      key={branch.id}
                      className="arch-probe-row arch-timing-branch"
                      data-health={branchHealth}
                    >
                      <span
                        className="arch-service-dot"
                        data-health={branchHealth}
                        aria-hidden="true"
                      />
                      <span className="arch-probe-name">{branch.label}</span>
                      <span className="arch-probe-detail">
                        {branch.status !== 'completed'
                          ? `${branch.status} · `
                          : isSlowest
                            ? 'slowest · '
                            : ''}
                        {Math.round(branch.elapsedMs)}ms
                      </span>
                    </li>
                  )
                })}
              </ul>
            </div>
          )}
          {inspectedDiagnostic.agentProbes &&
            inspectedDiagnostic.agentProbes.length > 0 && (
              <ul
                className="arch-probe-list"
                aria-label="Per-agent Foundry probes"
              >
                {inspectedDiagnostic.agentProbes.map((probe) => {
                  const isSlow = isFoundryAgentSlow(probe)
                  const probeHealth =
                    probe.status !== 'ready'
                      ? 'error'
                      : isSlow
                        ? 'warning'
                        : 'healthy'
                  return (
                    <li
                      key={probe.id}
                      className="arch-probe-row"
                      data-health={probeHealth}
                    >
                      <span
                        className="arch-service-dot"
                        data-health={probeHealth}
                        aria-hidden="true"
                      />
                      <span className="arch-probe-name">{probe.agent}</span>
                      <span className="arch-probe-detail">
                        {probe.status !== 'ready'
                          ? `${probe.errorType ?? 'Unavailable'}${
                              probe.elapsedMs !== undefined
                                ? ` · ${Math.round(probe.elapsedMs)}ms`
                                : ''
                            }`
                          : isSlow
                            ? `Slow · ${Math.round(probe.elapsedMs!)}ms`
                            : `Ready${
                                probe.elapsedMs !== undefined
                                  ? ` · ${Math.round(probe.elapsedMs)}ms`
                                  : ''
                              }`}
                      </span>
                    </li>
                  )
                })}
              </ul>
            )}
          {inspectedDiagnostic.checks.length > 0 && (
            <ul className="arch-diag-checks">
              {inspectedDiagnostic.checks.map((check) => (
                <li key={check}>{check}</li>
              ))}
            </ul>
          )}
        </div>
      )}
      {isLab && requestsForInspectedNode.length > 0 && (
        <div
          className="arch-node-requests"
          aria-label="Recent tab requests touching this hop"
        >
          <div className="arch-timing-head">
            <span>Recent tab requests on this hop</span>
            <span>{requestsForInspectedNode.length}</span>
          </div>
          <ul className="arch-node-request-list">
            {requestsForInspectedNode.map(
              ({ measurement, diagnosis, isFaultHop }) => {
                const isPicked = selectedMeasurementId === measurement.id
                return (
                  <li key={measurement.id}>
                    <button
                      type="button"
                      className={
                        isPicked
                          ? 'arch-node-request-btn is-selected'
                          : 'arch-node-request-btn'
                      }
                      data-health={diagnosis.status}
                      onClick={() => onInspectRequest(measurement)}
                    >
                      <span
                        className="arch-service-dot"
                        data-health={diagnosis.status}
                        aria-hidden="true"
                      />
                      <span className="arch-node-request-name">
                        {measurement.agent}
                      </span>
                      <span className="arch-node-request-meta">
                        {isFaultHop ? 'Fault hop · ' : ''}
                        {diagnosis.badge} ·{' '}
                        {(measurement.duration / 1000).toFixed(1)}s
                      </span>
                    </button>
                  </li>
                )
              },
            )}
          </ul>
        </div>
      )}
      {isLab ? (
        <details className="arch-specs-disclosure" open={specsOpen}>
          <summary
            className="arch-specs-summary"
            onClick={(event) => {
              event.preventDefault()
              setSpecsOverride({
                key: specsContextKey,
                open: !specsOpen,
              })
            }}
          >
            <span>Infrastructure specs</span>
            <ChevronDown size={14} aria-hidden="true" />
          </summary>
          <dl className="arch-spec-grid">
            {combinedSpecs.map(([key, value]) => (
              <div key={key} className="arch-spec-row">
                <dt className="arch-spec-k">{key}</dt>
                <dd className="arch-spec-v">{value}</dd>
              </div>
            ))}
          </dl>
        </details>
      ) : (
        <dl className="arch-spec-grid">
          {combinedSpecs.map(([key, value]) => (
            <div key={key} className="arch-spec-row">
              <dt className="arch-spec-k">{key}</dt>
              <dd className="arch-spec-v">{value}</dd>
            </div>
          ))}
        </dl>
      )}
    </section>
  )
}
