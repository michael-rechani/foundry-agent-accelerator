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
  type Measurement,
} from '../performance-stats.ts'
import type { ArchMode } from './topology.ts'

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
}

export type LiveProbeDetails = {
  checkedAt?: string
  probedLive?: boolean
  foundry?: FoundryProbeDetail
  cosmos?: CosmosProbeDetail
  mcp?: McpProbeDetail
}

export type LiveHealthOverview = {
  status: NodeHealthStatus
  label: string
  summary: string
  issueCount: number
  tabIssueCount: number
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

function formatKnowledgeMode(mode: string | undefined): string {
  if (mode === 'azure_ai_search') return 'Azure AI Search'
  if (mode === 'curated') return 'curated corpus'
  return mode ?? 'curated corpus'
}

function chipStatusLabel(
  status: NodeHealthStatus,
  probeKind: ProbeKind,
  elapsedMs?: number,
): string {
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

export function isIssueMeasurement(measurement: Measurement): boolean {
  return (
    measurement.outcome === 'failed' ||
    measurement.outcome === 'timed-out' ||
    (measurement.failedTools?.length ?? 0) > 0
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
  }

  if (measurement.outcome === 'completed') {
    const path = fullSuccessPath(archMode, routedViaAuto)
    const failedTools = measurement.failedTools ?? []
    if (failedTools.length > 0) {
      const uniqueFailed = [...new Set(failedTools)]
      return {
        ...base,
        status: 'warning',
        badge: 'TOOL CHECK ISSUE',
        headline: `Reply finished (${durationLabel}), but a tool check failed`,
        detail: `Unverified tool call${uniqueFailed.length === 1 ? '' : 's'}: ${uniqueFailed.join(', ')}. The agent fell back or retried without a verified receipt.`,
        faultNodeId: 'workers',
        activeNodes: path.nodes,
        activeEdges: path.edges,
        waves: path.waves,
        checks: [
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
      code !== 'incomplete_response')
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
      activeNodes: ['client', 'frontdoor', 'aca', 'dnsmi', 'pebus', targetNode],
      activeEdges: [
        'e-client-afd',
        'e-afd-aca',
        'e-aca-dns',
        'e-aca-pe',
        targetEdge,
      ],
      waves: [
        ['e-client-afd'],
        ['e-afd-aca'],
        ['e-aca-dns', 'e-aca-pe'],
        [targetEdge],
      ],
      checks: [
        'Click "Run live check" to confirm whether Foundry or Cosmos DB is currently degraded.',
        'Verify Private DNS resolution for privatelink.services.ai.azure.com and cognitiveservices.azure.com.',
        'Confirm the Container App User-Assigned Managed Identity still has Cognitive Services User / Azure AI User RBAC.',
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

export function buildLiveHealthOverview(
  health: DependencyHealthSnapshot | null,
  measurements: Measurement[],
  archMode: ArchMode,
): LiveHealthOverview {
  const loading = !health || health.loading
  const checkError = Boolean(health?.error)
  const foundryStatus = mapDependencyStatus(
    health?.data?.foundry,
    loading,
    checkError,
  )
  const cosmosStatus = mapDependencyStatus(
    health?.data?.cosmos,
    loading,
    checkError,
  )

  const mcpDetail = health?.data?.mcpDetail
  const foundryDetail = health?.data?.foundryDetail
  const cosmosDetail = health?.data?.cosmosDetail

  const mcpStatus: NodeHealthStatus = checkError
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

  const latest =
    measurements.length > 0 ? measurements[measurements.length - 1] : null
  const latestDiag = latest ? diagnoseMeasurement(latest, archMode) : null
  const tabIssueCount = measurements.filter(isIssueMeasurement).length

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

  const searchNodeStatus: NodeHealthStatus = isPreview
    ? 'off'
    : mcpDetail?.searchStatus !== undefined
      ? mapDependencyStatus(mcpDetail.searchStatus, loading, checkError)
      : 'idle'

  let acaNodeStatus: NodeHealthStatus = labStatus
  if (acaNodeStatus === 'healthy' && mcpStatus === 'error') {
    acaNodeStatus = searchNodeStatus === 'error' ? 'warning' : 'error'
  }

  let effectiveFoundryStatus: NodeHealthStatus = foundryStatus
  if (
    effectiveFoundryStatus === 'healthy' &&
    latestDiag &&
    (latestDiag.faultNodeId === 'workers' ||
      latestDiag.faultNodeId === 'coordinator' ||
      latestDiag.faultNodeId === 'router')
  ) {
    effectiveFoundryStatus = latestDiag.status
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
    triage: foundryStatus,
    coordinator:
      latestDiag?.faultNodeId === 'coordinator'
        ? latestDiag.status
        : foundryStatus,
    workers:
      latestDiag?.faultNodeId === 'workers' ? latestDiag.status : foundryStatus,
    router:
      latestDiag?.faultNodeId === 'router' ? latestDiag.status : foundryStatus,
    cosmos: cosmosStatus,
  }
  if (searchNodeStatus !== 'idle') {
    nodeStatus.search = searchNodeStatus
  }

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
      statusLabel: chipStatusLabel(mcpStatus, 'probed', mcpDetail?.elapsedMs),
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
        foundryDetail?.elapsedMs,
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
      ),
      probeKind: 'probed',
    },
  ]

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
    label = `${issueCount} ${issueCount === 1 ? 'warning' : 'warnings'} to review`
    summary =
      'Live services are up, with a recent warning or unverified tool check to inspect below.'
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
    summary = `Live backend probes are healthy now, but ${tabIssueCount} earlier ${tabIssueCount === 1 ? 'request' : 'requests'} in this browser tab failed or had an unverified tool check. Select a request to inspect its path.`
  }

  const probeDetails: LiveProbeDetails | undefined = health?.data
    ? {
        checkedAt: health.data.checkedAt,
        probedLive: health.data.probedLive,
        foundry: foundryDetail,
        cosmos: cosmosDetail,
        mcp: mcpDetail,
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
    if (m.searchMs !== undefined) parts.push(`${formatMs(m.searchMs)} probe`)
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
): NodeDiagnostic {
  const status = overview.nodeStatus[nodeId] ?? 'idle'
  const details = overview.probeDetails
  const { probeKind, probeLabel } = classifyNodeProbe(nodeId, details)
  const { meta: probeMeta, agentProbes } = buildProbeMeta(nodeId, details)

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

  let summary =
    'No live probe — /api/health/dependencies does not query this infrastructure component directly; inspect its specs and Terraform module below.'

  if (nodeId === 'frontdoor' || nodeId === 'client') {
    summary =
      status === 'healthy'
        ? 'Inferred from this browser session — this page loaded normally through Front Door, with no external synthetic probe.'
        : status === 'error' || status === 'warning'
          ? 'A recent request in this browser tab failed or warned at the edge hop.'
          : summary
  } else if (nodeId === 'aca') {
    const mcp = details?.mcp
    if (status === 'healthy') {
      summary = mcp
        ? `Lab Container reachability is inferred from this browser session (not externally probed). Its hosted MCP tool plane passed a live probe (${mcp.toolCount ?? 0} tools, ${formatKnowledgeMode(mcp.knowledgeMode)}).`
        : 'Lab Container reachability is inferred from this browser session — this page and API calls succeeded without an external synthetic probe.'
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
    } else if (status === 'warning') {
      summary =
        'Foundry probe succeeded, but a recent request in this tab reported a warning or unverified tool check.'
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
    statusLabel: statusLabelFor(status),
    probeKind,
    probeLabel,
    summary,
    probeMeta,
    agentProbes,
    checks: DEFAULT_NODE_CHECKS[nodeId] ?? [
      'Check Azure Monitor logs and resource health in the Azure Portal for this component.',
    ],
  }
}
