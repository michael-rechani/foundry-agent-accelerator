// Pure live troubleshooting engine for the Architecture / Troubleshooting Map.
// Uses erasable TypeScript only so `node --test` can import it directly.

import type {
  CosmosProbeDetail,
  DependencyHealthSnapshot,
  DependencyStatus,
  FoundryAgentProbe,
  FoundryProbeDetail,
  McpProbeDetail,
} from '../dependency-health.ts'
import {
  formatMeasurementModel,
  formatTurnTimings,
  slowestSpecialist,
  type Measurement,
  type TurnTimings,
} from '../performance-stats.ts'
import type { ArchMode } from './topology.ts'

// Slowness alert thresholds calibrated above normal cold probes (~2.9s total /
// ~2.3s single agent) to avoid false alarms while catching real latency spikes.
export const FOUNDRY_PROBE_SLOW_MS = 3500
export const FOUNDRY_AGENT_SLOW_MS = 2500
export const COSMOS_PROBE_SLOW_MS = 500
export const MCP_PROBE_SLOW_MS = 300
export const SLOW_TURN_MS = 15000
export const SLOW_SPECIALIST_MS = 8000
export const SLOW_TRIAGE_MS = 3000

export type NodeHealthStatus =
  'healthy' | 'warning' | 'error' | 'checking' | 'off' | 'idle'

export type ProbeKind = 'probed' | 'inferred' | 'unprobed'

export type ServiceCheckChip = {
  id: 'edge' | 'lab' | 'mcp' | 'foundry' | 'cosmos'
  nodeId: string
  name: string
  status: NodeHealthStatus
  statusLabel: string
  probeKind: ProbeKind
}

export type RequestDiagnosis = {
  measurementId: string
  status: 'healthy' | 'warning' | 'error'
  badge: string
  headline: string
  detail: string
  faultNodeId: string | null
  activeNodes: string[]
  activeEdges: string[]
  waves: string[][]
  checks: string[]
  reference?: string
  agent: string
  durationMs: number
  modelLabel: string
  outcome: Measurement['outcome']
  at: number
  timings?: TurnTimings
}

export type LiveProbeDetails = {
  checkedAt?: string
  probedLive?: boolean
  foundry?: FoundryProbeDetail
  cosmos?: CosmosProbeDetail
  mcp?: McpProbeDetail
  slowProbes?: {
    foundry: boolean
    cosmos: boolean
    mcp: boolean
  }
}

export type LiveHealthOverview = {
  status: NodeHealthStatus
  label: string
  summary: string
  issueCount: number
  tabIssueCount: number
  authExpired?: boolean
  services: ServiceCheckChip[]
  nodeStatus: Record<string, NodeHealthStatus>
  probeDetails?: LiveProbeDetails
}

export type NodeDiagnostic = {
  status: NodeHealthStatus
  statusLabel: string
  probeKind: ProbeKind
  probeLabel: string
  summary: string
  probeMeta?: string
  agentProbes?: FoundryAgentProbe[]
  checks: string[]
}

function formatMs(value: number): string {
  return `${Math.round(value)}ms`
}

export function isFoundryAgentSlow(probe: FoundryAgentProbe): boolean {
  return (
    probe.status === 'ready' &&
    probe.elapsedMs !== undefined &&
    probe.elapsedMs >= FOUNDRY_AGENT_SLOW_MS
  )
}

export function slowFoundryAgents(
  detail: FoundryProbeDetail | undefined,
): FoundryAgentProbe[] {
  return (detail?.agents ?? []).filter(isFoundryAgentSlow)
}

export function isFoundryProbeSlow(
  status: DependencyStatus | undefined,
  detail: FoundryProbeDetail | undefined,
): boolean {
  if (status !== 'ready' || !detail) return false
  if (
    detail.elapsedMs !== undefined &&
    detail.elapsedMs >= FOUNDRY_PROBE_SLOW_MS
  ) {
    return true
  }
  return slowFoundryAgents(detail).length > 0
}

export function isCosmosProbeSlow(
  status: DependencyStatus | undefined,
  detail: CosmosProbeDetail | undefined,
): boolean {
  return (
    status === 'ready' &&
    detail?.elapsedMs !== undefined &&
    detail.elapsedMs >= COSMOS_PROBE_SLOW_MS
  )
}

export function isMcpProbeSlow(
  status: DependencyStatus | undefined,
  detail: McpProbeDetail | undefined,
): boolean {
  return (
    status === 'ready' &&
    detail?.elapsedMs !== undefined &&
    detail.elapsedMs >= MCP_PROBE_SLOW_MS
  )
}

function slowestFoundryAgentMs(
  detail: FoundryProbeDetail | undefined,
): number | undefined {
  const slow = slowFoundryAgents(detail)
  if (!slow.length) return undefined
  return Math.max(...slow.map((agent) => agent.elapsedMs ?? 0))
}

function formatKnowledgeMode(mode: string | undefined): string {
  if (mode === 'azure_ai_search') return 'Azure AI Search'
  if (mode === 'curated') return 'curated corpus'
  return mode ?? 'curated corpus'
}

function chipStatusLabel(
  status: NodeHealthStatus,
  probeKind: ProbeKind,
  elapsedMs?: number,
  slow = false,
): string {
  if (slow && status === 'warning') {
    return elapsedMs !== undefined ? `Slow · ${formatMs(elapsedMs)}` : 'Slow'
  }
  const base = statusLabelFor(status)
  if (probeKind === 'inferred') {
    return status === 'healthy' ? `${base} · session` : base
  }
  if (
    elapsedMs !== undefined &&
    status !== 'checking' &&
    status !== 'off' &&
    status !== 'idle'
  ) {
    return `${base} · ${formatMs(elapsedMs)}`
  }
  return base
}

function mapDependencyStatus(
  status: DependencyStatus | undefined,
  loading: boolean,
  error: boolean,
): NodeHealthStatus {
  if (error) return 'error'
  if (loading && (!status || status === 'unknown')) return 'checking'
  switch (status) {
    case 'ready':
      return 'healthy'
    case 'degraded':
      return 'error'
    case 'starting':
      return 'checking'
    case 'disabled':
      return 'off'
    default:
      return loading ? 'checking' : 'warning'
  }
}

export function statusLabelFor(status: NodeHealthStatus): string {
  switch (status) {
    case 'healthy':
      return 'Healthy'
    case 'warning':
      return 'Needs attention'
    case 'error':
      return 'Failing'
    case 'checking':
      return 'Checking...'
    case 'off':
      return 'Off'
    default:
      return 'No live probe'
  }
}

function effectiveTurnDurationMs(measurement: Measurement): number {
  return Math.max(measurement.duration, measurement.timings?.totalMs ?? 0)
}

export function isIssueMeasurement(measurement: Measurement): boolean {
  return (
    measurement.outcome === 'failed' ||
    measurement.outcome === 'timed-out' ||
    (measurement.failedTools?.length ?? 0) > 0 ||
    (measurement.outcome === 'completed' &&
      effectiveTurnDurationMs(measurement) >= SLOW_TURN_MS)
  )
}

function fullSuccessPath(
  archMode: ArchMode,
  routedViaAuto: boolean,
): { nodes: string[]; edges: string[]; waves: string[][] } {
  if (archMode === 'current') {
    return {
      nodes: [
        'client',
        'frontdoor',
        'aca',
        'pebus',
        'coordinator',
        'workers',
        'router',
      ],
      edges: [
        'e-client-afd',
        'e-afd-aca',
        'e-aca-pe',
        'e-pe-coord',
        'e-coord-work',
        'e-work-rtr',
        'e-rtr-work',
        'e-work-coord',
        'e-coord-pe',
        'e-pe-aca',
        'e-aca-afd',
      ],
      waves: [
        ['e-client-afd'],
        ['e-afd-aca'],
        ['e-aca-pe'],
        ['e-pe-coord'],
        ['e-coord-work'],
        ['e-work-rtr'],
        ['e-rtr-work'],
        ['e-work-coord'],
        ['e-coord-pe'],
        ['e-pe-aca'],
        ['e-aca-afd'],
      ],
    }
  }
  if (routedViaAuto) {
    return {
      nodes: [
        'client',
        'frontdoor',
        'aca',
        'pebus',
        'triage',
        'workers',
        'router',
      ],
      edges: [
        'e-client-afd',
        'e-afd-aca',
        'e-aca-pe',
        'e-pe-triage',
        'e-triage-pe',
        'e-pe-work',
        'e-work-rtr',
        'e-rtr-work',
        'e-work-pe',
        'e-pe-aca',
        'e-aca-afd',
      ],
      waves: [
        ['e-client-afd'],
        ['e-afd-aca'],
        ['e-aca-pe'],
        ['e-pe-triage'],
        ['e-triage-pe'],
        ['e-pe-work'],
        ['e-work-rtr'],
        ['e-rtr-work'],
        ['e-work-pe'],
        ['e-pe-aca'],
        ['e-aca-afd'],
      ],
    }
  }
  return {
    nodes: ['client', 'frontdoor', 'aca', 'pebus', 'workers', 'router'],
    edges: [
      'e-client-afd',
      'e-afd-aca',
      'e-aca-pe',
      'e-pe-work',
      'e-work-rtr',
      'e-rtr-work',
      'e-work-pe',
      'e-pe-aca',
      'e-aca-afd',
    ],
    waves: [
      ['e-client-afd'],
      ['e-afd-aca'],
      ['e-aca-pe'],
      ['e-pe-work'],
      ['e-work-rtr'],
      ['e-rtr-work'],
      ['e-work-pe'],
      ['e-pe-aca'],
      ['e-aca-afd'],
    ],
  }
}

function outboundPathTo(
  archMode: ArchMode,
  routedViaAuto: boolean,
  stopNode: 'coordinator' | 'workers' | 'router',
): { nodes: string[]; edges: string[]; waves: string[][] } {
  const path = fullSuccessPath(archMode, routedViaAuto)
  const stopEdge =
    stopNode === 'router'
      ? 'e-work-rtr'
      : stopNode === 'coordinator'
        ? 'e-pe-coord'
        : archMode === 'current'
          ? 'e-coord-work'
          : 'e-pe-work'
  const edgeIdx = path.edges.indexOf(stopEdge)
  const nodeIdx = path.nodes.indexOf(stopNode)
  return {
    nodes: nodeIdx >= 0 ? path.nodes.slice(0, nodeIdx + 1) : path.nodes,
    edges: edgeIdx >= 0 ? path.edges.slice(0, edgeIdx + 1) : path.edges,
    waves: edgeIdx >= 0 ? path.waves.slice(0, edgeIdx + 1) : path.waves,
  }
}

export type NodeRequestMatch = {
  measurement: Measurement
  diagnosis: RequestDiagnosis
  isFaultHop: boolean
}

export function getRequestsTouchingNode(
  nodeId: string,
  measurements: readonly Measurement[],
  archMode: ArchMode,
  limit = 4,
): NodeRequestMatch[] {
  const matches: NodeRequestMatch[] = []
  for (let i = measurements.length - 1; i >= 0; i -= 1) {
    const measurement = measurements[i]
    const diagnosis = diagnoseMeasurement(measurement, archMode)
    const isFaultHop = diagnosis.faultNodeId === nodeId
    if (isFaultHop || diagnosis.activeNodes.includes(nodeId)) {
      matches.push({ measurement, diagnosis, isFaultHop })
      if (matches.length >= limit) break
    }
  }
  return matches
}

function isKnowledgeToolName(toolName: string): boolean {
  return /search|knowledge|policy_guidance/i.test(toolName)
}

function isMcpToolName(toolName: string): boolean {
  return /^mcp[_-]/i.test(toolName)
}

export function diagnoseMeasurement(
  measurement: Measurement,
  archMode: ArchMode,
): RequestDiagnosis {
  const code = measurement.errorCode ?? ''
  const httpStatus = measurement.httpStatus
  const modelLabel = formatMeasurementModel(measurement)
  const durationLabel = `${(measurement.duration / 1000).toFixed(1)}s`
  const routedViaAuto = Boolean(measurement.routedViaAuto)
  const base = {
    measurementId: measurement.id,
    reference: measurement.reference,
    agent: measurement.agent,
    durationMs: measurement.duration,
    modelLabel,
    outcome: measurement.outcome,
    at: measurement.at,
    ...(measurement.timings ? { timings: measurement.timings } : {}),
  }

  if (measurement.outcome === 'completed') {
    const path = fullSuccessPath(archMode, routedViaAuto)
    const failedTools = measurement.failedTools ?? []
    if (failedTools.length > 0) {
      const uniqueFailed = [...new Set(failedTools)]
      const knowledgeToolFailed = uniqueFailed.some(isKnowledgeToolName)
      const mcpToolFailed =
        !knowledgeToolFailed && uniqueFailed.some(isMcpToolName)
      const faultNodeId = knowledgeToolFailed
        ? 'search'
        : mcpToolFailed
          ? 'aca'
          : 'workers'
      const activeNodes = knowledgeToolFailed
        ? [...new Set([...path.nodes, 'search'])]
        : path.nodes
      const activeEdges = knowledgeToolFailed
        ? [...new Set([...path.edges, 'e-pe-search'])]
        : path.edges
      const waves = knowledgeToolFailed
        ? [...path.waves.slice(0, 3), ['e-pe-search'], ...path.waves.slice(3)]
        : path.waves
      return {
        ...base,
        status: 'warning',
        badge: 'TOOL CHECK ISSUE',
        headline: `Reply finished (${durationLabel}), but a tool check failed`,
        detail: `Unverified tool call${uniqueFailed.length === 1 ? '' : 's'}: ${uniqueFailed.join(', ')}. The agent fell back or retried without a verified receipt.`,
        faultNodeId,
        activeNodes,
        activeEdges,
        waves,
        checks: knowledgeToolFailed
          ? [
              'Inspect the AI Search Private Endpoint and MCP knowledge tool status via "Run live check" above.',
              'Open the reply in Chat and expand the tool checks to inspect the query and error receipt.',
              'Verify Search Index Data Reader RBAC and KNOWLEDGE_SEARCH_ENDPOINT / KNOWLEDGE_SEARCH_INDEX settings.',
            ]
          : mcpToolFailed
            ? [
                'Inspect the MCP Tool Plane probe on Container Apps (/api/mcp) via "Run live check" above.',
                'Open the reply in Chat and expand the tool checks to inspect the MCP input arguments and error.',
                'Check ContainerAppConsoleLogs for /api/mcp errors matching this Reference ID.',
              ]
            : [
                'Open the reply in Chat and expand the tool checks to inspect the input arguments and error.',
                'Check whether the hosted agent runtime needs an updated bundle or stricter tool schema.',
                'Review Foundry project traces for the failed tool invocation.',
              ],
      }
    }
    const routeSummary =
      routedViaAuto && measurement.routedTarget
        ? `Routed via Auto-route to ${measurement.routedTarget}.`
        : `Handled directly by ${measurement.agent}.`
    const effectiveMs = effectiveTurnDurationMs(measurement)
    const specialistMs = measurement.timings?.specialistMs
    const specialistSlow =
      specialistMs !== undefined && specialistMs >= SLOW_SPECIALIST_MS
    if (effectiveMs >= SLOW_TURN_MS || specialistSlow) {
      const slowDurationLabel = `${(effectiveMs / 1000).toFixed(1)}s`
      const timings = measurement.timings
      const triageMs = timings?.triageMs
      const triageDominated =
        triageMs !== undefined &&
        triageMs >= SLOW_TRIAGE_MS &&
        triageMs >= effectiveMs / 2
      const faultNodeId = triageDominated
        ? archMode === 'streamlined'
          ? 'triage'
          : 'coordinator'
        : 'workers'
      const breakdown = formatTurnTimings(timings, { includeSlowest: true })
      const slowest = slowestSpecialist(timings)
      const isMulti = (timings?.specialists?.length ?? 0) > 1
      const detail = breakdown
        ? triageDominated
          ? `${breakdown}. Auto-route triage took most of the turn time.`
          : isMulti && slowest
            ? `${breakdown}. Parallel specialist execution waited on ${slowest.label}.`
            : triageMs !== undefined &&
                specialistMs !== undefined &&
                effectiveMs < SLOW_TURN_MS
              ? `${breakdown}. App Router triage stayed fast while the Foundry specialist dominated turn latency.`
              : `${breakdown}. ${routeSummary}`
        : `${routeSummary} Reply exceeded the ${(SLOW_TURN_MS / 1000).toFixed(0)}s slow-turn threshold.`
      return {
        ...base,
        durationMs: effectiveMs,
        status: 'warning',
        badge: 'SLOW',
        headline: `Slow reply (${slowDurationLabel})`,
        detail: detail.trim(),
        faultNodeId,
        activeNodes: path.nodes,
        activeEdges: path.edges,
        waves: path.waves,
        checks: triageDominated
          ? [
              'Check Auto-route triage model latency, cold starts, and TPM quota in Foundry Tracing or Azure Monitor.',
              'Copy the Reference ID to inspect intent-classification latency in Container Apps and Foundry logs.',
              'Run "Run live check" above to confirm whether Foundry or MCP probes are currently slow.',
            ]
          : [
              'Check hosted-agent cold starts, tool-call latency, or model-router TPM quota in Foundry Tracing / Azure Monitor.',
              'Expand the reply\u2019s "Worked for ..." drawer in Chat to inspect per-stage timings and tool receipts.',
              'Run "Run live check" above to confirm whether Foundry, Cosmos DB, or MCP probes are currently slow.',
            ],
      }
    }
    const toolsSummary =
      measurement.toolCount && measurement.toolCount > 0
        ? ` ${measurement.toolCount} verified tool check${measurement.toolCount === 1 ? '' : 's'}.`
        : ''
    const modelSummary = modelLabel !== '—' ? ` Model: ${modelLabel}.` : ''
    return {
      ...base,
      status: 'healthy',
      badge: 'COMPLETED',
      headline: `Healthy end-to-end reply in ${durationLabel}`,
      detail: `${routeSummary}${toolsSummary}${modelSummary}`.trim(),
      faultNodeId: null,
      activeNodes: path.nodes,
      activeEdges: path.edges,
      waves: path.waves,
      checks: [
        'All hops from Browser → Front Door → Container Apps → Private Endpoint → Microsoft Foundry succeeded.',
      ],
    }
  }

  if (measurement.outcome === 'stopped') {
    const path = outboundPathTo(archMode, routedViaAuto, 'workers')
    return {
      ...base,
      status: 'warning',
      badge: 'STOPPED',
      headline: `Stopped waiting after ${durationLabel}`,
      detail:
        measurement.message ||
        'You cancelled waiting before the reply finished. Remote work may still complete in Foundry.',
      faultNodeId: 'workers',
      activeNodes: path.nodes,
      activeEdges: path.edges,
      waves: path.waves,
      checks: [
        'Retry the message if you still need an answer.',
        'If replies routinely take >15s, inspect cold-start latency on the hosted agent or model router.',
      ],
    }
  }

  // Microsoft Foundry model-router rate limit (HTTP 429 rate_limited)
  if (code === 'rate_limited') {
    const path = outboundPathTo(archMode, routedViaAuto, 'router')
    return {
      ...base,
      status: 'error',
      badge: 'RATE LIMITED (429)',
      headline: 'Microsoft Foundry model-router hit rate limits (HTTP 429)',
      detail:
        measurement.message ||
        'The Foundry model-router deployment rejected this turn because TPM or RPM quota was exhausted.',
      faultNodeId: 'router',
      activeNodes: path.nodes,
      activeEdges: path.edges,
      waves: path.waves,
      checks: [
        'Check model-router TPM/RPM quota and 429 throttling metrics in Microsoft Foundry and Azure Monitor.',
        'Verify whether APIM AI Gateway token-rate limits or GlobalStandard deployment capacity were exceeded.',
        'Increase model-router TPM capacity in terraform/model-router.tf or retry with backoff.',
      ],
    }
  }

  // Private Link DNS or Entra RBAC authorization failure (HTTP 403 forbidden)
  if (code === 'forbidden') {
    const targetNode = archMode === 'current' ? 'coordinator' : 'workers'
    const targetEdge = archMode === 'current' ? 'e-pe-coord' : 'e-pe-work'
    return {
      ...base,
      status: 'error',
      badge: 'PRIVATE AUTH / DNS (403)',
      headline:
        'Private Link DNS or Entra RBAC denied backend access (HTTP 403)',
      detail:
        measurement.message ||
        'The private call to Microsoft Foundry was rejected due to missing Entra Managed Identity RBAC or Private DNS misrouting.',
      faultNodeId: 'pebus',
      activeNodes: ['client', 'frontdoor', 'aca', 'pebus', targetNode],
      activeEdges: ['e-client-afd', 'e-afd-aca', 'e-aca-pe', targetEdge],
      waves: [['e-client-afd'], ['e-afd-aca'], ['e-aca-pe'], [targetEdge]],
      checks: [
        'Verify Private DNS zones (privatelink.services.ai.azure.com, cognitiveservices.azure.com) resolve to Private Endpoint NICs.',
        'Confirm the Container App User-Assigned Managed Identity holds Azure AI User and Cognitive Services User RBAC.',
        'Confirm public_network_access_enabled = false is not blocking traffic routed outside the Private Endpoint.',
      ],
    }
  }

  // Edge / Auth / WAF / Network failures
  if (
    code === 'network_unreachable' ||
    code === 'request_not_allowed' ||
    httpStatus === 401 ||
    httpStatus === 403
  ) {
    const headline =
      code === 'network_unreachable'
        ? 'Browser could not reach Azure Front Door'
        : httpStatus === 401
          ? 'Sign-in session expired at the edge (HTTP 401)'
          : 'Blocked at Azure Front Door WAF or origin check (HTTP 403)'
    return {
      ...base,
      status: 'error',
      badge: httpStatus ? `EDGE HTTP ${httpStatus}` : 'EDGE UNREACHABLE',
      headline,
      detail:
        measurement.message ||
        'The request stopped before reaching the Lab container.',
      faultNodeId: 'frontdoor',
      activeNodes: ['client', 'frontdoor'],
      activeEdges: ['e-client-afd'],
      waves: [['e-client-afd']],
      checks: [
        httpStatus === 401
          ? 'Refresh the page to renew your Microsoft Entra Easy Auth sign-in session.'
          : 'Check Azure Front Door WAF logs (FrontDoorWebApplicationFirewallLog) using the Reference ID.',
        'If the prompt included code snippets or unusual symbols, simplify them to rule out a WAF false positive.',
        'Confirm your network allows HTTPS to the Front Door endpoint.',
      ],
    }
  }

  // The owner's spending protections: a daily turn limit or a pause. These are not the busy gate, so they
  // are matched first and never shown as "LAB BUSY".
  if (
    code === 'daily_limit_caller' ||
    code === 'daily_limit_lab' ||
    code === 'lab_paused'
  ) {
    const paused = code === 'lab_paused'
    return {
      ...base,
      status: paused ? 'error' : 'warning',
      badge: paused ? 'LAB PAUSED (503)' : 'LAB DAILY LIMIT (429)',
      headline: paused
        ? 'The Lab owner has paused new model turns'
        : code === 'daily_limit_lab'
          ? 'The Lab has used all of its daily model turns'
          : 'This caller has used its daily model turns',
      detail:
        measurement.message ||
        'The Lab refused the turn before calling any model, to protect spending.',
      faultNodeId: 'aca',
      activeNodes: ['client', 'frontdoor', 'aca'],
      activeEdges: ['e-client-afd', 'e-afd-aca'],
      waves: [['e-client-afd'], ['e-afd-aca']],
      checks: paused
        ? [
            'Ask the Lab owner to resume the Lab. They do this by setting WORKBENCH_PAUSED back to false.',
            'Pages and saved chats still work while the Lab is paused.',
          ]
        : [
            'The count restarts at midnight UTC. Try again then.',
            'To allow more turns today, the Lab owner can raise WORKBENCH_DAILY_TURNS_PER_CALLER or WORKBENCH_DAILY_TURNS_PER_LAB.',
          ],
    }
  }

  // Lab concurrency / input / gateway failures at Container Apps
  if (
    code === 'busy' ||
    code === 'request_too_large' ||
    code === 'invalid_request' ||
    code === 'response_too_large' ||
    code === 'preview_only' ||
    code === 'library_preview_disabled' ||
    httpStatus === 413 ||
    httpStatus === 429 ||
    (httpStatus !== undefined &&
      httpStatus >= 500 &&
      measurement.outcome !== 'timed-out' &&
      code !== 'backend_unavailable' &&
      code !== 'timeout' &&
      code !== 'incomplete_response' &&
      code !== 'cosmos_unavailable' &&
      code !== 'history_unavailable' &&
      !code.includes('cosmos') &&
      code !== 'triage_error' &&
      !code.includes('triage'))
  ) {
    const isWarn = code === 'busy' || httpStatus === 429
    return {
      ...base,
      status: isWarn ? 'warning' : 'error',
      badge: isWarn
        ? 'LAB BUSY (429)'
        : httpStatus
          ? `LAB HTTP ${httpStatus}`
          : 'LAB ERROR',
      headline: isWarn
        ? 'Lab concurrency limit reached on Container Apps'
        : 'Container Apps Lab failed to process the request',
      detail:
        measurement.message ||
        'The request reached the Lab container, which returned an error.',
      faultNodeId: 'aca',
      activeNodes: ['client', 'frontdoor', 'aca'],
      activeEdges: ['e-client-afd', 'e-afd-aca'],
      waves: [['e-client-afd'], ['e-afd-aca']],
      checks: [
        isWarn
          ? 'Wait a few seconds for in-flight turns to finish, then retry.'
          : 'Check Container App revision logs in Azure Monitor / Log Analytics using the Reference ID.',
        'Verify the active Container App revision is healthy and scaled cleanly.',
        httpStatus === 504
          ? 'HTTP 504 indicates Front Door waited past its origin timeout — check slow Foundry calls.'
          : 'Run "Run live check" above to confirm Foundry and Cosmos DB private links are healthy.',
      ],
    }
  }

  // Private Link / Foundry connectivity failure
  if (code === 'backend_unavailable') {
    const targetNode = archMode === 'current' ? 'coordinator' : 'workers'
    const targetEdge = archMode === 'current' ? 'e-pe-coord' : 'e-pe-work'
    return {
      ...base,
      status: 'error',
      badge: 'PRIVATE LINK / FOUNDRY',
      headline: 'Lab could not reach Microsoft Foundry over Private Endpoint',
      detail:
        measurement.message ||
        'The Container App tried to call Foundry privately and the backend connection failed.',
      faultNodeId: 'pebus',
      activeNodes: ['client', 'frontdoor', 'aca', 'pebus', targetNode],
      activeEdges: ['e-client-afd', 'e-afd-aca', 'e-aca-pe', targetEdge],
      waves: [['e-client-afd'], ['e-afd-aca'], ['e-aca-pe'], [targetEdge]],
      checks: [
        'Click "Run live check" to confirm whether Foundry or Cosmos DB is currently degraded.',
        'Verify Private DNS resolution for privatelink.services.ai.azure.com and cognitiveservices.azure.com.',
        'Confirm the Container App User-Assigned Managed Identity still has Cognitive Services User / Azure AI User RBAC.',
      ],
    }
  }

  // Cosmos DB / chat history failure
  if (
    code === 'cosmos_unavailable' ||
    code === 'history_unavailable' ||
    code.includes('cosmos')
  ) {
    return {
      ...base,
      status: 'error',
      badge: 'COSMOS DB',
      headline: 'Lab could not read or write chat state in Azure Cosmos DB',
      detail:
        measurement.message ||
        'The private Cosmos DB request failed over the Private Endpoint.',
      faultNodeId: 'cosmos',
      activeNodes: ['client', 'frontdoor', 'aca', 'pebus', 'cosmos'],
      activeEdges: ['e-client-afd', 'e-afd-aca', 'e-aca-pe', 'e-pe-cosmos'],
      waves: [['e-client-afd'], ['e-afd-aca'], ['e-aca-pe'], ['e-pe-cosmos']],
      checks: [
        'Click "Run live check" above to verify live Cosmos DB Private Endpoint latency and status.',
        'Confirm the Lab Managed Identity holds Cosmos DB Data Contributor RBAC with local auth disabled.',
        'Check Cosmos DB RU throttling and Private DNS (privatelink.documents.azure.com).',
      ],
    }
  }

  // Auto-Route triage failure
  if (
    code === 'triage_failed' ||
    code === 'routing_failed' ||
    code.includes('triage')
  ) {
    const targetNode = archMode === 'current' ? 'coordinator' : 'triage'
    const targetEdge = archMode === 'current' ? 'e-pe-coord' : 'e-pe-triage'
    return {
      ...base,
      status: 'error',
      badge: 'TRIAGE FAILED',
      headline: 'Auto-Route triage could not classify the request',
      detail:
        measurement.message ||
        'The intent-classification call failed before reaching a specialist agent.',
      faultNodeId: targetNode,
      activeNodes: ['client', 'frontdoor', 'aca', 'pebus', targetNode],
      activeEdges: ['e-client-afd', 'e-afd-aca', 'e-aca-pe', targetEdge],
      waves: [['e-client-afd'], ['e-afd-aca'], ['e-aca-pe'], [targetEdge]],
      checks: [
        'Verify the Triage model-router deployment in Microsoft Foundry is healthy and within TPM quota.',
        'Retry with a specific specialist selected directly if Auto-Route triage is degraded.',
      ],
    }
  }

  // Content safety filter at Foundry Models
  if (code === 'content_filtered') {
    const path = outboundPathTo(archMode, routedViaAuto, 'router')
    return {
      ...base,
      status: 'warning',
      badge: 'CONTENT FILTER',
      headline: 'Foundry content safety filter blocked this turn',
      detail:
        measurement.message ||
        'The model deployment declined to answer because of a content safety policy.',
      faultNodeId: 'router',
      activeNodes: path.nodes,
      activeEdges: path.edges,
      waves: path.waves,
      checks: [
        'Rephrase the prompt with clearer business context and retry.',
        'Review content filter thresholds on the model-router deployment in Microsoft Foundry.',
      ],
    }
  }

  // Timeout / incomplete / fallback Foundry hosted-agent error
  const isTimeout = measurement.outcome === 'timed-out' || code === 'timeout'
  const path = outboundPathTo(archMode, routedViaAuto, 'router')
  const targetNode = archMode === 'current' ? 'coordinator' : 'workers'
  return {
    ...base,
    status: 'error',
    badge: isTimeout ? 'TIMEOUT' : 'AGENT ERROR',
    headline: isTimeout
      ? `Hosted agent timed out after ${durationLabel}`
      : `Request failed on ${measurement.agent}`,
    detail:
      measurement.message ||
      'The hosted agent did not return a complete reply.',
    faultNodeId: targetNode,
    activeNodes: path.nodes,
    activeEdges: path.edges,
    waves: path.waves,
    checks: [
      isTimeout
        ? 'Hosted agents can take extra time on a cold container start — wait a moment and retry.'
        : 'Copy the Reference ID and inspect the hosted agent logs in Microsoft Foundry.',
      'Confirm the published agent version is started and its model deployment (model-router) has quota.',
      'Check whether a tool call loop or large input caused the turn to exceed the request deadline.',
    ],
  }
}

function mergeFaultStatus(
  probeStatus: NodeHealthStatus,
  diag: RequestDiagnosis | null,
  nodeId: string,
): NodeHealthStatus {
  if (diag?.faultNodeId !== nodeId) return probeStatus
  if (probeStatus === 'error') return 'error'
  return diag.status
}

export function buildLiveHealthOverview(
  health: DependencyHealthSnapshot | null,
  measurements: Measurement[],
  archMode: ArchMode,
): LiveHealthOverview {
  const tabIssueCount = measurements.filter(isIssueMeasurement).length
  if (health?.authExpired) {
    const authExpiredSummary =
      'Your Microsoft Entra sign-in session expired. Refresh the page to sign in again and resume live probes.'
    return {
      status: 'warning',
      label: 'Sign-in expired',
      summary: authExpiredSummary,
      issueCount: 1,
      tabIssueCount,
      authExpired: true,
      services: [
        {
          id: 'edge',
          nodeId: 'frontdoor',
          name: 'Front Door',
          status: 'warning',
          statusLabel: 'Sign-in expired',
          probeKind: 'inferred',
        },
        {
          id: 'lab',
          nodeId: 'aca',
          name: 'Lab Container',
          status: 'idle',
          statusLabel: 'Unchecked',
          probeKind: 'inferred',
        },
        {
          id: 'mcp',
          nodeId: 'aca',
          name: 'MCP Tool Plane',
          status: 'idle',
          statusLabel: 'Unchecked',
          probeKind: 'probed',
        },
        {
          id: 'foundry',
          nodeId: archMode === 'current' ? 'coordinator' : 'workers',
          name: 'Foundry & Models',
          status: 'idle',
          statusLabel: 'Unchecked',
          probeKind: 'probed',
        },
        {
          id: 'cosmos',
          nodeId: 'cosmos',
          name: 'History (Cosmos)',
          status: 'idle',
          statusLabel: 'Unchecked',
          probeKind: 'probed',
        },
      ],
      nodeStatus: {
        client: 'warning',
        frontdoor: 'warning',
        aca: 'idle',
        dnsmi: 'idle',
        pebus: 'idle',
        triage: 'idle',
        coordinator: 'idle',
        workers: 'idle',
        router: 'idle',
        cosmos: 'idle',
        search: 'idle',
      },
    }
  }

  const loading = !health || health.loading
  const checkError = Boolean(health?.error)
  const mcpDetail = health?.data?.mcpDetail
  const foundryDetail = health?.data?.foundryDetail
  const cosmosDetail = health?.data?.cosmosDetail

  const foundrySlow =
    !loading &&
    !checkError &&
    isFoundryProbeSlow(health?.data?.foundry, foundryDetail)
  const cosmosSlow =
    !loading &&
    !checkError &&
    isCosmosProbeSlow(health?.data?.cosmos, cosmosDetail)
  const mcpSlow =
    !loading && !checkError && isMcpProbeSlow(health?.data?.mcp, mcpDetail)

  const rawFoundryStatus = mapDependencyStatus(
    health?.data?.foundry,
    loading,
    checkError,
  )
  const foundryStatus: NodeHealthStatus =
    rawFoundryStatus === 'healthy' && foundrySlow ? 'warning' : rawFoundryStatus

  const rawCosmosStatus = mapDependencyStatus(
    health?.data?.cosmos,
    loading,
    checkError,
  )
  const cosmosStatus: NodeHealthStatus =
    rawCosmosStatus === 'healthy' && cosmosSlow ? 'warning' : rawCosmosStatus

  const rawMcpStatus: NodeHealthStatus = checkError
    ? 'error'
    : health?.data?.mcp !== undefined
      ? mapDependencyStatus(health.data.mcp, loading, checkError)
      : loading
        ? 'checking'
        : health?.data?.status === 'disabled'
          ? 'off'
          : health?.data?.status === 'starting'
            ? 'checking'
            : 'idle'
  const mcpStatus: NodeHealthStatus =
    rawMcpStatus === 'healthy' && mcpSlow ? 'warning' : rawMcpStatus

  const latest =
    measurements.length > 0 ? measurements[measurements.length - 1] : null
  const latestDiag = latest ? diagnoseMeasurement(latest, archMode) : null

  let edgeStatus: NodeHealthStatus = 'healthy'
  if (latestDiag?.faultNodeId === 'frontdoor') {
    edgeStatus = latestDiag.status
  }

  let labStatus: NodeHealthStatus = checkError ? 'error' : 'healthy'
  if (latestDiag?.faultNodeId === 'aca') {
    labStatus = latestDiag.status
  }

  const isPreview =
    !loading &&
    !checkError &&
    (health?.data?.status === 'disabled' ||
      (foundryStatus === 'off' && cosmosStatus === 'off'))

  const rawSearchNodeStatus: NodeHealthStatus = isPreview
    ? 'off'
    : mcpDetail?.searchStatus !== undefined
      ? mapDependencyStatus(mcpDetail.searchStatus, loading, checkError)
      : 'idle'
  const restrictedSearchStatus: NodeHealthStatus =
    !isPreview &&
    mcpDetail?.restrictedSearchStatus !== undefined &&
    mcpDetail.restrictedSearchStatus !== 'disabled'
      ? mapDependencyStatus(
          mcpDetail.restrictedSearchStatus,
          loading,
          checkError,
        )
      : 'idle'
  const searchSlow =
    (rawSearchNodeStatus === 'healthy' &&
      mcpDetail?.searchMs !== undefined &&
      mcpDetail.searchMs >= MCP_PROBE_SLOW_MS) ||
    (restrictedSearchStatus === 'healthy' &&
      mcpDetail?.restrictedSearchMs !== undefined &&
      mcpDetail.restrictedSearchMs >= MCP_PROBE_SLOW_MS)
  const searchNodeStatus: NodeHealthStatus =
    rawSearchNodeStatus === 'error' || restrictedSearchStatus === 'error'
      ? 'error'
      : searchSlow || restrictedSearchStatus === 'warning'
        ? 'warning'
        : rawSearchNodeStatus

  let acaNodeStatus: NodeHealthStatus = labStatus
  if (acaNodeStatus === 'healthy' && mcpStatus === 'error') {
    acaNodeStatus = searchNodeStatus === 'error' ? 'warning' : 'error'
  } else if (acaNodeStatus === 'healthy' && mcpStatus === 'warning') {
    acaNodeStatus = 'warning'
  }

  let effectiveFoundryStatus: NodeHealthStatus = foundryStatus
  if (
    effectiveFoundryStatus !== 'error' &&
    latestDiag?.faultNodeId &&
    FOUNDRY_NODE_IDS.has(latestDiag.faultNodeId)
  ) {
    if (latestDiag.status === 'error' || effectiveFoundryStatus === 'healthy') {
      effectiveFoundryStatus = latestDiag.status
    }
  }

  let peStatus: NodeHealthStatus = isPreview ? 'off' : 'healthy'
  if (checkError || (foundryStatus === 'error' && cosmosStatus === 'error')) {
    peStatus = 'error'
  } else if (
    foundryStatus === 'error' ||
    cosmosStatus === 'error' ||
    searchNodeStatus === 'error' ||
    latestDiag?.faultNodeId === 'pebus'
  ) {
    peStatus = latestDiag?.faultNodeId === 'pebus' ? 'error' : 'warning'
  } else if (
    foundryStatus === 'checking' ||
    cosmosStatus === 'checking' ||
    mcpStatus === 'checking'
  ) {
    peStatus = 'checking'
  }

  const nodeStatus: Record<string, NodeHealthStatus> = {
    client: edgeStatus === 'error' ? 'warning' : 'healthy',
    frontdoor: edgeStatus,
    aca: acaNodeStatus,
    dnsmi: peStatus,
    pebus: peStatus,
    triage: mergeFaultStatus(foundryStatus, latestDiag, 'triage'),
    coordinator: mergeFaultStatus(foundryStatus, latestDiag, 'coordinator'),
    workers: mergeFaultStatus(foundryStatus, latestDiag, 'workers'),
    router: mergeFaultStatus(foundryStatus, latestDiag, 'router'),
    cosmos: mergeFaultStatus(cosmosStatus, latestDiag, 'cosmos'),
  }
  const mergedSearchStatus = mergeFaultStatus(
    searchNodeStatus,
    latestDiag,
    'search',
  )
  if (mergedSearchStatus !== 'idle') {
    nodeStatus.search = mergedSearchStatus
  }

  const foundryChipMs =
    foundryDetail?.elapsedMs ?? slowestFoundryAgentMs(foundryDetail)

  const services: ServiceCheckChip[] = [
    {
      id: 'edge',
      nodeId: 'frontdoor',
      name: 'Front Door',
      status: edgeStatus,
      statusLabel: chipStatusLabel(edgeStatus, 'inferred'),
      probeKind: 'inferred',
    },
    {
      id: 'lab',
      nodeId: 'aca',
      name: 'Lab Container',
      status: labStatus,
      statusLabel: chipStatusLabel(labStatus, 'inferred'),
      probeKind: 'inferred',
    },
    {
      id: 'mcp',
      nodeId: 'aca',
      name: 'MCP Tool Plane',
      status: mcpStatus,
      statusLabel: chipStatusLabel(
        mcpStatus,
        'probed',
        mcpDetail?.elapsedMs,
        mcpSlow,
      ),
      probeKind: 'probed',
    },
    {
      id: 'foundry',
      nodeId: archMode === 'current' ? 'coordinator' : 'workers',
      name: 'Foundry & Models',
      status: effectiveFoundryStatus,
      statusLabel: chipStatusLabel(
        effectiveFoundryStatus,
        'probed',
        foundryChipMs,
        foundrySlow,
      ),
      probeKind: 'probed',
    },
    {
      id: 'cosmos',
      nodeId: 'cosmos',
      name: 'History (Cosmos)',
      status: cosmosStatus,
      statusLabel: chipStatusLabel(
        cosmosStatus,
        'probed',
        cosmosDetail?.elapsedMs,
        cosmosSlow,
      ),
      probeKind: 'probed',
    },
  ]

  const slowServiceNames: string[] = []
  if (mcpSlow) slowServiceNames.push('MCP Tool Plane')
  if (foundrySlow) slowServiceNames.push('Foundry & Models')
  if (cosmosSlow) slowServiceNames.push('History (Cosmos)')

  const serviceIssueCount = services.filter(
    (s) => s.status === 'error' || s.status === 'warning',
  ).length
  const anyError = services.some((s) => s.status === 'error')
  const anyWarning = services.some((s) => s.status === 'warning')
  const anyChecking = services.some((s) => s.status === 'checking')

  let status: NodeHealthStatus = 'healthy'
  let label = 'All live checks healthy'
  let summary =
    'Foundry, Cosmos DB, and MCP tool plane live probes passed; Front Door and Lab Container reachability is inferred from this browser session.'
  let issueCount = serviceIssueCount

  if (anyError) {
    status = 'error'
    issueCount = Math.max(serviceIssueCount, tabIssueCount)
    label = `${issueCount} ${issueCount === 1 ? 'issue' : 'issues'} detected`
    summary =
      'Click a red or amber component on the map (or select a recent request) to inspect what failed and what to check next.'
  } else if (anyWarning) {
    status = 'warning'
    issueCount = Math.max(serviceIssueCount, tabIssueCount)
    if (slowServiceNames.length > 0) {
      label =
        tabIssueCount > 0
          ? `${slowServiceNames.length} slow ${slowServiceNames.length === 1 ? 'probe' : 'probes'} · ${tabIssueCount} ${tabIssueCount === 1 ? 'issue' : 'issues'} in tab`
          : `${slowServiceNames.length} slow live ${slowServiceNames.length === 1 ? 'probe' : 'probes'}`
      summary = `All live services are reachable (no outage), but ${slowServiceNames.join(', ')} responded slower than expected. Click an amber component to inspect probe timings.`
    } else {
      label = `${issueCount} ${issueCount === 1 ? 'warning' : 'warnings'} to review`
      summary =
        'Live services are up, with a recent warning or slow/unverified request to inspect below.'
    }
  } else if (anyChecking) {
    status = 'checking'
    issueCount = tabIssueCount
    label = 'Checking live services...'
    summary =
      'Querying /api/health/dependencies across Foundry, Cosmos DB, and MCP tool plane.'
  } else if (isPreview) {
    status = 'off'
    issueCount = tabIssueCount
    label = 'Preview only'
    summary =
      'Local preview mode has no live Microsoft Foundry or Cosmos DB private connections.'
  } else if (tabIssueCount > 0) {
    status = 'warning'
    issueCount = tabIssueCount
    label = `Live probes healthy · ${tabIssueCount} ${tabIssueCount === 1 ? 'issue' : 'issues'} in tab`
    summary = `Live backend probes are healthy now, but ${tabIssueCount} earlier ${tabIssueCount === 1 ? 'request' : 'requests'} in this browser tab failed, ran slowly, or had an unverified tool check. Select a request to inspect its path.`
  }

  const probeDetails: LiveProbeDetails | undefined = health?.data
    ? {
        checkedAt: health.data.checkedAt,
        probedLive: health.data.probedLive,
        foundry: foundryDetail,
        cosmos: cosmosDetail,
        mcp: mcpDetail,
        slowProbes: {
          foundry: foundrySlow,
          cosmos: cosmosSlow,
          mcp: mcpSlow,
        },
      }
    : undefined

  return {
    status,
    label,
    summary,
    issueCount,
    tabIssueCount,
    services,
    nodeStatus,
    probeDetails,
  }
}

const DEFAULT_NODE_CHECKS: Record<string, string[]> = {
  client: [
    'Confirm your browser has an active Microsoft Entra sign-in session.',
    'Check browser DevTools Network tab for blocked requests or strict CSP errors.',
  ],
  frontdoor: [
    'Look up the Reference ID (X-Azure-Ref) in FrontDoorAccessLog / FrontDoorWebApplicationFirewallLog.',
    'Verify Microsoft Entra Easy Auth session cookies and WAF rule exclusions.',
  ],
  aca: [
    'Check active revision status and stdout/stderr logs in ContainerAppConsoleLogs.',
    'Verify managed identity environment variables, concurrency limits, and private /api/mcp tool plane health.',
  ],
  dnsmi: [
    'Verify all 12 Private DNS Zones are linked to the spoke VNet.',
    'Confirm User-Assigned Managed Identity RBAC assignments on Foundry, Cosmos DB, AI Search, and Key Vault.',
  ],
  pebus: [
    'Confirm all Private Endpoint connections are in Approved state with valid private DNS A records.',
    'Verify NSG rules allow spoke VNet traffic to the Private Endpoints subnet on TCP 443.',
  ],
  triage: [
    'Check Auto-route model deployment health and latency in Microsoft Foundry.',
    'Verify Auto-Route returns direct specialist IDs, bounded multi targets (2-3), or a clarifying question on ambiguous input.',
  ],
  coordinator: [
    'Confirm the hosted Coordinator agent is running and has RBAC to invoke specialist agents.',
    'Inspect Coordinator traces in Foundry Portal using the request Reference ID.',
  ],
  workers: [
    'Confirm the Hosted Agent container is started (or the native Prompt Agent version exists) in Microsoft Foundry.',
    'Expand tool checks on the chat turn to verify every local lookup, MCP knowledge search, and calculator receipt passed.',
  ],
  router: [
    'Check model-router TPM quota, deployment state, and content safety thresholds in Foundry (plus APIM AI Gateway token limits if enabled).',
    'Review per-call model attribution on the Performance & pricing page.',
  ],
  cosmos: [
    'Verify Cosmos DB Private Endpoint DNS (privatelink.documents.azure.com) and local-auth-disabled RBAC.',
    'Check Cosmos DB Data Contributor role assignment for the Lab Managed Identity.',
  ],
  search: [
    'Verify AI Search Private Endpoint DNS (privatelink.search.windows.net) and local_authentication_enabled = false.',
    'Confirm index-scoped Search Index Data Reader RBAC and KNOWLEDGE_SEARCH_ENDPOINT / KNOWLEDGE_SEARCH_INDEX settings.',
  ],
}

const FOUNDRY_NODE_IDS = new Set(['workers', 'coordinator', 'triage', 'router'])

function formatProbeTime(iso: string | undefined): string | null {
  if (!iso) return null
  const ms = Date.parse(iso)
  if (Number.isNaN(ms)) return null
  return new Date(ms).toLocaleTimeString([], {
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  })
}

function buildProbeMeta(
  nodeId: string,
  details: LiveProbeDetails | undefined,
): { meta?: string; agentProbes?: FoundryAgentProbe[] } {
  if (!details) return {}
  const time = formatProbeTime(details.checkedAt)

  if (FOUNDRY_NODE_IDS.has(nodeId) && details.foundry) {
    const f = details.foundry
    const parts: string[] = []
    if (f.elapsedMs !== undefined) parts.push(`${formatMs(f.elapsedMs)} total`)
    if (f.tokenMs !== undefined) parts.push(`token ${formatMs(f.tokenMs)}`)
    if (f.readMs !== undefined) parts.push(`read ${formatMs(f.readMs)}`)
    if (f.errorType) parts.push(`error: ${f.errorType}`)
    if (time) parts.push(`probed ${time}`)
    return {
      meta: parts.length ? parts.join(' · ') : undefined,
      agentProbes: f.agents?.length ? f.agents : undefined,
    }
  }

  if (nodeId === 'cosmos' && details.cosmos) {
    const c = details.cosmos
    const parts: string[] = []
    if (c.elapsedMs !== undefined) parts.push(`${formatMs(c.elapsedMs)} probe`)
    if (c.errorType) parts.push(`error: ${c.errorType}`)
    if (time) parts.push(`probed ${time}`)
    return { meta: parts.length ? parts.join(' · ') : undefined }
  }

  if (nodeId === 'aca' && details.mcp) {
    const m = details.mcp
    const parts: string[] = []
    if (m.toolCount !== undefined) {
      parts.push(`${m.toolCount} MCP ${m.toolCount === 1 ? 'tool' : 'tools'}`)
    }
    if (m.knowledgeMode) parts.push(formatKnowledgeMode(m.knowledgeMode))
    if (m.elapsedMs !== undefined) parts.push(`${formatMs(m.elapsedMs)} probe`)
    if (m.searchStatus && m.searchStatus !== 'disabled') {
      const searchPart =
        m.searchMs !== undefined
          ? `AI Search ${m.searchStatus} (${formatMs(m.searchMs)})`
          : `AI Search ${m.searchStatus}`
      parts.push(searchPart)
    }
    if (m.errorType) parts.push(`error: ${m.errorType}`)
    if (time) parts.push(`probed ${time}`)
    return { meta: parts.length ? parts.join(' · ') : undefined }
  }

  if (nodeId === 'search' && details.mcp) {
    const m = details.mcp
    const parts: string[] = []
    if (m.knowledgeMode) parts.push(formatKnowledgeMode(m.knowledgeMode))
    if (m.searchMs !== undefined) parts.push(`Internal ${formatMs(m.searchMs)}`)
    if (m.restrictedSearchStatus && m.restrictedSearchStatus !== 'disabled') {
      const restrictedPart =
        m.restrictedSearchMs !== undefined
          ? `Restricted ${m.restrictedSearchStatus} (${formatMs(m.restrictedSearchMs)})`
          : `Restricted ${m.restrictedSearchStatus}`
      parts.push(restrictedPart)
    }
    if (m.errorType) parts.push(`error: ${m.errorType}`)
    if (time) parts.push(`probed ${time}`)
    return { meta: parts.length ? parts.join(' · ') : undefined }
  }

  return {}
}

function classifyNodeProbe(
  nodeId: string,
  details: LiveProbeDetails | undefined,
): { probeKind: ProbeKind; probeLabel: string } {
  if (FOUNDRY_NODE_IDS.has(nodeId) || nodeId === 'cosmos') {
    return { probeKind: 'probed', probeLabel: 'Live backend probe' }
  }
  if (nodeId === 'search') {
    if (details?.mcp?.searchStatus !== undefined) {
      return {
        probeKind: 'probed',
        probeLabel:
          details.mcp.searchStatus === 'disabled'
            ? 'Live MCP probe (search unconfigured)'
            : 'Live backend probe',
      }
    }
    return { probeKind: 'unprobed', probeLabel: 'No live probe' }
  }
  if (nodeId === 'aca') {
    return {
      probeKind: 'inferred',
      probeLabel: details?.mcp
        ? 'Inferred (browser session) · Live MCP probe'
        : 'Inferred from this browser session',
    }
  }
  if (nodeId === 'frontdoor' || nodeId === 'client') {
    return {
      probeKind: 'inferred',
      probeLabel: 'Inferred from this browser session',
    }
  }
  if (nodeId === 'pebus' || nodeId === 'dnsmi') {
    return {
      probeKind: 'inferred',
      probeLabel: 'Inferred from private dependency probes',
    }
  }
  return { probeKind: 'unprobed', probeLabel: 'No live probe' }
}

export function getNodeDiagnostic(
  nodeId: string,
  overview: LiveHealthOverview,
  selectedDiagnosis: RequestDiagnosis | null,
  options?: { simulated?: boolean },
): NodeDiagnostic {
  const status = overview.nodeStatus[nodeId] ?? 'idle'
  const details = overview.probeDetails
  const { probeKind, probeLabel } = classifyNodeProbe(nodeId, details)
  const { meta: probeMeta, agentProbes } = buildProbeMeta(nodeId, details)

  if (options?.simulated && selectedDiagnosis) {
    if (
      selectedDiagnosis.faultNodeId === nodeId ||
      (!selectedDiagnosis.faultNodeId &&
        selectedDiagnosis.activeNodes.includes(nodeId))
    ) {
      return {
        status: selectedDiagnosis.status,
        statusLabel: statusLabelFor(selectedDiagnosis.status),
        probeKind: 'inferred',
        probeLabel: 'Guided walkthrough',
        summary: `${selectedDiagnosis.headline}. ${selectedDiagnosis.detail}`,
        checks: selectedDiagnosis.checks,
      }
    }
  }

  if (selectedDiagnosis && selectedDiagnosis.faultNodeId === nodeId) {
    return {
      status: selectedDiagnosis.status,
      statusLabel: statusLabelFor(selectedDiagnosis.status),
      probeKind,
      probeLabel,
      summary: `${selectedDiagnosis.headline}. ${selectedDiagnosis.detail}`,
      probeMeta,
      agentProbes,
      checks: selectedDiagnosis.checks,
    }
  }

  if (overview.authExpired) {
    const refreshCheck =
      'Refresh the page to sign in again with Microsoft Entra and resume live dependency probes.'
    if (nodeId === 'frontdoor' || nodeId === 'client') {
      return {
        status: 'warning',
        statusLabel: 'Sign-in expired',
        probeKind,
        probeLabel,
        summary:
          'Your Microsoft Entra sign-in session expired. Refresh the page to sign in again and resume live probes.',
        checks: [refreshCheck],
      }
    }
    if (
      nodeId === 'aca' ||
      nodeId === 'cosmos' ||
      nodeId === 'search' ||
      nodeId === 'pebus' ||
      nodeId === 'dnsmi' ||
      FOUNDRY_NODE_IDS.has(nodeId)
    ) {
      return {
        status: 'idle',
        statusLabel: 'Unchecked',
        probeKind,
        probeLabel,
        summary:
          'Live probes are paused because your Microsoft Entra sign-in session expired. Refresh the page to sign in again and resume live checks.',
        checks: [refreshCheck],
      }
    }
  }

  let summary =
    'No live probe — /api/health/dependencies does not query this infrastructure component directly; inspect its specs and Terraform module below.'
  let statusLabel = statusLabelFor(status)
  let checks = DEFAULT_NODE_CHECKS[nodeId] ?? [
    'Check Azure Monitor logs and resource health in the Azure Portal for this component.',
  ]

  if (nodeId === 'frontdoor' || nodeId === 'client') {
    summary =
      status === 'healthy'
        ? 'Inferred from this browser session — this page loaded normally through Front Door, with no external probe.'
        : status === 'error' || status === 'warning'
          ? 'A recent request in this browser tab failed or warned at the edge hop.'
          : summary
  } else if (nodeId === 'aca') {
    const mcp = details?.mcp
    if (status === 'healthy') {
      summary = mcp
        ? `Lab Container reachability is inferred from this browser session (not externally probed). Its hosted MCP tool plane passed a live probe (${mcp.toolCount ?? 0} tools, ${formatKnowledgeMode(mcp.knowledgeMode)}).`
        : 'Lab Container reachability is inferred from this browser session — this page and API calls succeeded without an external probe.'
    } else if (status === 'warning' && details?.slowProbes?.mcp && mcp) {
      const slowMs =
        mcp.elapsedMs !== undefined ? formatMs(mcp.elapsedMs) : 'slow'
      statusLabel = mcp.elapsedMs !== undefined ? `Slow · ${slowMs}` : 'Slow'
      summary = `Lab Container is reachable, but the MCP tool plane probe responded in ${slowMs} (Slow · ${slowMs}, threshold ${MCP_PROBE_SLOW_MS}ms). Check container cold starts, Foundry Tracing, or Azure Monitor.`
      checks = [
        'Check Container Apps cold starts, CPU throttling, and AI Search latency in Azure Monitor / Foundry Tracing.',
        ...checks,
      ]
    } else if (status === 'error' || status === 'warning') {
      summary = mcp?.errorType
        ? `Hosted MCP tool plane probe failed (${mcp.errorType}) or a recent request hit an error in the Lab Container.`
        : 'A live check or recent request reported an error in the Lab Container.'
    } else if (status === 'checking') {
      summary = 'Running live MCP tool plane probe inside the Lab Container...'
    } else if (status === 'off') {
      summary = 'Preview mode — live private dependency probes are disabled.'
    }
  } else if (nodeId === 'search') {
    const mcp = details?.mcp
    if (mcp?.searchStatus === 'disabled') {
      summary =
        'Azure AI Search is not configured for this Lab — MCP knowledge search is running in curated-corpus mode.'
    } else if (status === 'healthy') {
      summary =
        'Live read-only Azure AI Search probe over Private Endpoint succeeded.'
    } else if (
      status === 'warning' &&
      mcp?.searchMs !== undefined &&
      mcp.searchMs >= MCP_PROBE_SLOW_MS
    ) {
      const slowMs = formatMs(mcp.searchMs)
      statusLabel = `Slow · ${slowMs}`
      summary = `Live Azure AI Search probe succeeded over Private Endpoint, but responded in ${slowMs} (Slow · ${slowMs}, threshold ${MCP_PROBE_SLOW_MS}ms).`
    } else if (status === 'warning') {
      summary =
        'Live Azure AI Search probe passed, or a recent knowledge tool call reported a warning.'
    } else if (status === 'error') {
      summary = mcp?.errorType
        ? `Live Azure AI Search probe over Private Endpoint failed (${mcp.errorType}).`
        : 'Live Azure AI Search probe over Private Endpoint failed.'
    } else if (status === 'off') {
      summary = 'Azure AI Search is disabled in this Lab configuration.'
    }
  } else if (FOUNDRY_NODE_IDS.has(nodeId)) {
    const f = details?.foundry
    const failingAgents = (f?.agents ?? []).filter(
      (agent) => agent.status !== 'ready',
    )
    const slowAgents = slowFoundryAgents(f)
    if (status === 'healthy') {
      summary =
        f?.agents && f.agents.length > 0
          ? `Live backend probe verified ${f.agents.length} visible Foundry ${f.agents.length === 1 ? 'agent' : 'agents'} over Private Endpoint.`
          : 'Live backend probe against Microsoft Foundry succeeded.'
    } else if (status === 'checking') {
      summary =
        'Running live Managed Identity token + per-agent probe against Microsoft Foundry...'
    } else if (status === 'off') {
      summary = 'Preview mode — live Microsoft Foundry probes are disabled.'
    } else if (status === 'warning' && details?.slowProbes?.foundry && f) {
      const totalSlow =
        f.elapsedMs !== undefined && f.elapsedMs >= FOUNDRY_PROBE_SLOW_MS
      const headlineMs = totalSlow
        ? f.elapsedMs
        : (slowestFoundryAgentMs(f) ?? f.elapsedMs)
      statusLabel =
        headlineMs !== undefined ? `Slow · ${formatMs(headlineMs)}` : 'Slow'
      if (slowAgents.length > 0) {
        const named = slowAgents
          .map((a) => `${a.agent} (Slow · ${formatMs(a.elapsedMs!)})`)
          .join(', ')
        summary = totalSlow
          ? `Live Foundry probe succeeded in ${formatMs(f.elapsedMs!)} (threshold ${FOUNDRY_PROBE_SLOW_MS}ms), with slow agent ${slowAgents.length === 1 ? 'probe' : 'probes'}: ${named}. Check cold starts, Foundry Tracing, or Azure Monitor.`
          : `Live Foundry probe succeeded, but ${named} exceeded the ${FOUNDRY_AGENT_SLOW_MS}ms per-agent threshold. Check cold starts, Foundry Tracing, or Azure Monitor.`
      } else {
        summary = `Live Foundry probe succeeded in ${formatMs(f.elapsedMs!)} (Slow · ${formatMs(f.elapsedMs!)}, threshold ${FOUNDRY_PROBE_SLOW_MS}ms). Check cold starts, Foundry Tracing, or Azure Monitor.`
      }
      checks = [
        'Inspect hosted-agent cold starts, Managed Identity token timing, and model latency in Foundry Tracing or Azure Monitor.',
        ...checks,
      ]
    } else if (status === 'warning') {
      summary =
        'Foundry probe succeeded, but a recent request in this tab reported a warning, slow reply, or unverified tool check.'
    } else if (status === 'error') {
      summary =
        failingAgents.length > 0
          ? `Live Foundry probe failed on ${failingAgents.map((a) => a.agent).join(', ')}. Inspect per-agent timings below.`
          : f?.errorType
            ? `Live Foundry probe failed (${f.errorType}).`
            : 'Live Foundry dependency check failed or a recent request stopped at this hop.'
    }
  } else if (nodeId === 'cosmos') {
    const c = details?.cosmos
    if (status === 'healthy') {
      summary =
        'Live backend probe verified Cosmos DB private connectivity and RBAC.'
    } else if (status === 'checking') {
      summary = 'Running live Cosmos DB probe over Private Endpoint...'
    } else if (status === 'off') {
      summary = 'Cosmos DB history store is disabled in this Lab configuration.'
    } else if (status === 'warning' && details?.slowProbes?.cosmos && c) {
      const slowMs = c.elapsedMs !== undefined ? formatMs(c.elapsedMs) : 'slow'
      statusLabel = c.elapsedMs !== undefined ? `Slow · ${slowMs}` : 'Slow'
      summary = `Live Cosmos DB probe succeeded over Private Endpoint, but responded in ${slowMs} (Slow · ${slowMs}, threshold ${COSMOS_PROBE_SLOW_MS}ms). Check cold starts, RU throttling, Foundry Tracing, or Azure Monitor.`
      checks = [
        'Check Cosmos DB RU throttling, Private Endpoint latency, and container cold starts in Azure Monitor / Foundry Tracing.',
        ...checks,
      ]
    } else if (status === 'error') {
      summary = c?.errorType
        ? `Live Cosmos DB probe failed (${c.errorType}).`
        : 'Live Cosmos DB dependency check failed.'
    }
  } else if (nodeId === 'pebus' || nodeId === 'dnsmi') {
    if (status === 'healthy') {
      summary =
        'Inferred healthy from live private probes to Foundry, Cosmos DB, and MCP dependencies.'
    } else if (status === 'checking') {
      summary = 'Waiting for private endpoint dependency probes to complete...'
    } else if (status === 'off') {
      summary = 'Preview mode — private endpoint probes are disabled.'
    } else if (status === 'warning') {
      summary =
        'At least one downstream private dependency probe failed — check Foundry, Cosmos DB, or Azure AI Search.'
    } else if (status === 'error') {
      summary =
        'Private dependency probes failed or a recent request could not reach Private Endpoints.'
    }
  } else if (status === 'checking') {
    summary = 'Running live dependency probe against this component...'
  } else if (status === 'off') {
    summary = 'This optional dependency is disabled in this Lab configuration.'
  }

  return {
    status,
    statusLabel,
    probeKind,
    probeLabel,
    summary,
    probeMeta,
    agentProbes,
    checks,
  }
}

export type SimulatedWalkthroughId =
  | 'healthy-private-flow'
  | 'rate-limit-429'
  | 'slow-specialist'
  | 'private-auth-dns-fault'

export type SimulatedWalkthrough = {
  id: SimulatedWalkthroughId
  label: string
  shortSummary: string
  tone: 'healthy' | 'warning' | 'error'
  toolNames?: string[]
  foundryMs?: number
  toolMs?: number
  includesCosmos?: boolean
  measurement: Measurement
}

export const GUIDED_WALKTHROUGHS: readonly SimulatedWalkthrough[] = [
  {
    id: 'healthy-private-flow',
    label: 'Healthy Private Flow',
    shortSummary: 'Auto-Route → Specialist → MCP → Cosmos DB',
    tone: 'healthy',
    toolNames: ['lookup_account_plan', 'calculate_sla_elapsed'],
    foundryMs: 1180,
    toolMs: 185,
    includesCosmos: true,
    measurement: {
      id: 'sim-healthy-private-flow',
      agent: 'Auto-route',
      agentId: 'auto',
      outcome: 'completed',
      duration: 1860,
      at: 0,
      reference: 'SIM-HEALTHY-01',
      routedViaAuto: true,
      routedTarget: 'Customer Support',
      toolCount: 2,
      deployment: 'model-router',
      reportedModels: ['gpt-5-mini'],
      timings: {
        totalMs: 1860,
        triageMs: 410,
        specialistMs: 1365,
        specialists: [
          {
            id: 'customer-support-escalation',
            label: 'Customer Support',
            elapsedMs: 1365,
            status: 'completed',
          },
        ],
      },
    },
  },
  {
    id: 'rate-limit-429',
    label: '429 Rate Limit',
    shortSummary: 'Foundry model-router quota throttled',
    tone: 'error',
    measurement: {
      id: 'sim-rate-limit-429',
      agent: 'Auto-route',
      agentId: 'auto',
      outcome: 'failed',
      duration: 1420,
      at: 0,
      reference: 'SIM-429-QUOTA',
      httpStatus: 429,
      errorCode: 'rate_limited',
      routedViaAuto: true,
      routedTarget: 'Finance & Billing',
      deployment: 'model-router',
      message:
        'Microsoft Foundry model-router returned HTTP 429 (rate_limited): TPM quota exhausted.',
      timings: {
        totalMs: 1420,
        triageMs: 360,
        specialistMs: 1060,
      },
    },
  },
  {
    id: 'slow-specialist',
    label: 'Slow Specialist',
    shortSummary: '340ms triage vs 8.9s Foundry specialist',
    tone: 'warning',
    foundryMs: 8890,
    measurement: {
      id: 'sim-slow-specialist',
      agent: 'Auto-route',
      agentId: 'auto',
      outcome: 'completed',
      duration: 9420,
      at: 0,
      reference: 'SIM-SLOW-SPEC',
      routedViaAuto: true,
      routedTarget: 'Finance & Billing',
      deployment: 'model-router',
      reportedModels: ['gpt-5'],
      timings: {
        totalMs: 9420,
        triageMs: 340,
        specialistMs: 8890,
        specialists: [
          {
            id: 'finance-contract-control',
            label: 'Finance & Billing',
            elapsedMs: 8890,
            status: 'completed',
          },
        ],
      },
    },
  },
  {
    id: 'private-auth-dns-fault',
    label: 'Private Auth / DNS Fault',
    shortSummary: '403 Private Link / Entra RBAC denied',
    tone: 'error',
    measurement: {
      id: 'sim-private-auth-dns-fault',
      agent: 'Finance & Billing',
      agentId: 'finance-contract-control',
      outcome: 'failed',
      duration: 620,
      at: 0,
      reference: 'SIM-403-PRIVATE',
      httpStatus: 403,
      errorCode: 'forbidden',
      message:
        'Private Endpoint call to Microsoft Foundry returned HTTP 403 (forbidden): Private DNS or Entra RBAC denied access.',
    },
  },
]

export function getGuidedWalkthrough(
  id: SimulatedWalkthroughId | null | undefined,
): SimulatedWalkthrough | null {
  if (!id) return null
  return GUIDED_WALKTHROUGHS.find((item) => item.id === id) ?? null
}

export function diagnoseGuidedWalkthrough(
  walkthrough: SimulatedWalkthrough,
  archMode: ArchMode,
): RequestDiagnosis {
  const diag = diagnoseMeasurement(walkthrough.measurement, archMode)
  if (!walkthrough.includesCosmos) return diag
  const activeNodes = diag.activeNodes.includes('cosmos')
    ? diag.activeNodes
    : [...diag.activeNodes, 'cosmos']
  const activeEdges = diag.activeEdges.includes('e-pe-cosmos')
    ? diag.activeEdges
    : [...diag.activeEdges, 'e-pe-cosmos']
  const waves = [...diag.waves, ['e-pe-cosmos']]
  const toolPart =
    walkthrough.toolNames && walkthrough.toolNames.length > 0
      ? ` MCP tools (${walkthrough.toolMs ?? 0}ms): ${walkthrough.toolNames.join(', ')}.`
      : ''
  const foundryPart =
    walkthrough.foundryMs !== undefined
      ? ` Foundry model ${walkthrough.foundryMs}ms.`
      : ''
  return {
    ...diag,
    detail:
      `${diag.detail}${foundryPart}${toolPart} Thread state persisted privately to Cosmos DB.`.trim(),
    activeNodes,
    activeEdges,
    waves,
  }
}

export function findMeasurementByTarget(
  measurements: Measurement[],
  targetId: string | null | undefined,
): Measurement | null {
  const needle = targetId?.trim()
  if (!needle) return null
  return (
    measurements.find(
      (item) =>
        item.id === needle ||
        (item.reference !== undefined && item.reference === needle),
    ) ?? null
  )
}

// What a replay of a real request shows. The browser records the reply time and, when the server reports
// them, triage and specialist times, not per-hop timings, so the packets show the route's order only.
export function replayNote(measurement: Measurement): string {
  const stages = formatTurnTimings(measurement.timings)
  const total = `${(Math.max(0, measurement.duration) / 1000).toFixed(1)}s`
  return `Replaying this request’s route, inferred from its recorded outcome. Packet speed is illustrative, not measured${stages ? '; the recorded stages below play at their recorded durations' : ''}. Recorded in this tab: reply ${total}${stages ? ` (${stages})` : ''}.`
}

export type RecordedStage = {
  id: 'triage' | 'specialist' | 'rest'
  label: string
  ms: number
}

// The server's recorded stage durations for one request, in the order the server runs them: triage picks
// the specialist, then the specialist answers. Parallel specialists are one wall-clock stage, never
// separate spans. Server time outside both stages has no recorded position, so it is listed but not played.
// Returns null when the server reported no stage timings, so nothing is played as if it were measured.
export function recordedStages(
  measurement: Measurement,
): { stages: RecordedStage[]; totalMs: number } | null {
  const timings = measurement.timings
  if (
    !timings ||
    (timings.triageMs === undefined && timings.specialistMs === undefined)
  )
    return null
  const stages: RecordedStage[] = []
  if (timings.triageMs !== undefined)
    stages.push({ id: 'triage', label: 'Triage', ms: timings.triageMs })
  if (timings.specialistMs !== undefined)
    stages.push({
      id: 'specialist',
      label:
        (timings.specialists?.length ?? 0) > 1
          ? `Specialists, ${timings.specialists!.length} at once`
          : 'Specialist',
      ms: timings.specialistMs,
    })
  const staged = stages.reduce((sum, stage) => sum + stage.ms, 0)
  const rest = Math.round(timings.totalMs - staged)
  if (rest > 0)
    stages.push({ id: 'rest', label: 'Other server time', ms: rest })
  return { stages, totalMs: Math.max(timings.totalMs, staged) }
}

export function getNodeProbeLatencyMs(
  health: DependencyHealthSnapshot | null,
  nodeId: string,
): number | null {
  const data = health?.data
  if (!data || health?.loading || health?.authExpired || health?.error) {
    return null
  }
  if (nodeId === 'workers') {
    const ms =
      data.foundryDetail?.elapsedMs ?? slowestFoundryAgentMs(data.foundryDetail)
    return ms !== undefined ? Math.round(ms) : null
  }
  if (nodeId === 'cosmos') {
    return data.cosmosDetail?.elapsedMs !== undefined
      ? Math.round(data.cosmosDetail.elapsedMs)
      : null
  }
  if (nodeId === 'aca') {
    return data.mcpDetail?.elapsedMs !== undefined
      ? Math.round(data.mcpDetail.elapsedMs)
      : null
  }
  if (nodeId === 'search') {
    if (data.mcpDetail?.searchStatus === 'disabled') return null
    return data.mcpDetail?.searchMs !== undefined
      ? Math.round(data.mcpDetail.searchMs)
      : null
  }
  return null
}

export type DiagnosticReportInput = {
  timestamp?: string
  mode: 'live-trace' | 'simulated-walkthrough' | 'live-health'
  overview: LiveHealthOverview
  health: DependencyHealthSnapshot | null
  diagnosis: RequestDiagnosis | null
  measurement?: Measurement | null
  walkthrough?: SimulatedWalkthrough | null
  inspectedNodeName?: string
  inspectedNodeDiagnostic?: NodeDiagnostic | null
}

function serviceLatencySuffix(
  serviceId: ServiceCheckChip['id'],
  health: DependencyHealthSnapshot | null,
): string {
  const data = health?.data
  if (!data) return ''
  if (serviceId === 'foundry') {
    const ms =
      data.foundryDetail?.elapsedMs ?? slowestFoundryAgentMs(data.foundryDetail)
    if (ms !== undefined) return ` (latency_ms: ${Math.round(ms)})`
  }
  if (serviceId === 'cosmos' && data.cosmosDetail?.elapsedMs !== undefined) {
    return ` (latency_ms: ${Math.round(data.cosmosDetail.elapsedMs)})`
  }
  if (serviceId === 'mcp' && data.mcpDetail?.elapsedMs !== undefined) {
    const searchPart =
      data.mcpDetail.searchStatus &&
      data.mcpDetail.searchStatus !== 'disabled' &&
      data.mcpDetail.searchMs !== undefined
        ? `, search_ms: ${Math.round(data.mcpDetail.searchMs)}`
        : ''
    return ` (latency_ms: ${Math.round(data.mcpDetail.elapsedMs)}${searchPart})`
  }
  return ''
}

export function buildDiagnosticReport(input: DiagnosticReportInput): string {
  const timestamp = input.timestamp ?? new Date().toISOString()
  const modeLabel =
    input.mode === 'live-trace'
      ? 'Live trace'
      : input.mode === 'simulated-walkthrough'
        ? 'Guided walkthrough (not a live Azure request)'
        : 'Live health snapshot'

  const lines: string[] = [
    '# Foundry Agent Lab — Diagnostic Report',
    '',
    `- **Timestamp**: ${timestamp}`,
    `- **Mode**: ${modeLabel}`,
    `- **Overall Health**: ${input.overview.label} (${input.overview.status})`,
    '',
    '## Live Dependency Health',
  ]

  for (const service of input.overview.services) {
    const latency = serviceLatencySuffix(service.id, input.health)
    lines.push(
      `- **${service.name}**: ${service.statusLabel} (${service.status})${latency}`,
    )
  }

  if (input.diagnosis) {
    const diag = input.diagnosis
    const m = input.measurement ?? input.walkthrough?.measurement ?? null
    lines.push('', '## Active Trace')
    if (input.walkthrough) {
      lines.push(`- **Walkthrough**: ${input.walkthrough.label}`)
    } else {
      lines.push(`- **Agent**: ${diag.agent}`)
    }
    lines.push(
      `- **Verdict**: ${diag.badge} (${diag.status}) — ${diag.headline}`,
    )
    lines.push(`- **Fault Node**: ${diag.faultNodeId ?? 'None (healthy)'}`)
    if (m?.httpStatus !== undefined) {
      lines.push(`- **HTTP Status**: ${m.httpStatus}`)
    }
    if (m?.errorCode) {
      lines.push(`- **Error Code**: ${m.errorCode}`)
    }
    lines.push(`- **Reference**: ${diag.reference ?? 'Unavailable'}`)
    if (diag.modelLabel && diag.modelLabel !== '—') {
      lines.push(`- **Model**: ${diag.modelLabel}`)
    }

    const timingParts: string[] = [`elapsed_ms=${Math.round(diag.durationMs)}`]
    if (diag.timings?.triageMs !== undefined) {
      timingParts.push(`triage_ms=${Math.round(diag.timings.triageMs)}`)
    }
    const foundryMs = input.walkthrough?.foundryMs ?? diag.timings?.specialistMs
    if (foundryMs !== undefined) {
      timingParts.push(`foundry_ms=${Math.round(foundryMs)}`)
    }
    if (input.walkthrough?.toolMs !== undefined) {
      timingParts.push(`tool_ms=${Math.round(input.walkthrough.toolMs)}`)
    }
    lines.push(`- **Stage Timings**: ${timingParts.join(', ')}`)

    if (diag.checks.length > 0) {
      lines.push('', '## Recommended Checks')
      for (const check of diag.checks) {
        lines.push(`- ${check}`)
      }
    }
  } else if (input.inspectedNodeDiagnostic) {
    lines.push('', '## Inspected Component')
    if (input.inspectedNodeName) {
      lines.push(`- **Component**: ${input.inspectedNodeName}`)
    }
    lines.push(
      `- **Status**: ${input.inspectedNodeDiagnostic.statusLabel} (${input.inspectedNodeDiagnostic.status})`,
    )
    if (input.inspectedNodeDiagnostic.probeMeta) {
      lines.push(`- **Probe**: ${input.inspectedNodeDiagnostic.probeMeta}`)
    }
    if (input.inspectedNodeDiagnostic.checks.length > 0) {
      lines.push('', '## Recommended Checks')
      for (const check of input.inspectedNodeDiagnostic.checks) {
        lines.push(`- ${check}`)
      }
    }
  }

  return lines.join('\n')
}
