export type DependencyStatus =
  'ready' | 'degraded' | 'starting' | 'disabled' | 'unknown'

export type FoundryAgentProbe = {
  id: string
  agent: string
  kind: string
  status: DependencyStatus
  elapsedMs?: number
  errorType?: string
}

export type FoundryProbeDetail = {
  elapsedMs?: number
  tokenMs?: number
  readMs?: number
  agents?: FoundryAgentProbe[]
  errorType?: string
}

export type CosmosProbeDetail = {
  elapsedMs?: number
  errorType?: string
}

export type McpProbeDetail = {
  elapsedMs?: number
  toolCount?: number
  knowledgeMode?: string
  searchStatus?: DependencyStatus
  searchMs?: number
  restrictedSearchStatus?: DependencyStatus
  restrictedSearchMs?: number
  errorType?: string
}

export type DependencyHealth = {
  status: DependencyStatus
  foundry: DependencyStatus
  cosmos: DependencyStatus
  mcp?: DependencyStatus
  checkedAt?: string
  probedLive?: boolean
  foundryDetail?: FoundryProbeDetail
  cosmosDetail?: CosmosProbeDetail
  mcpDetail?: McpProbeDetail
}

export type DependencyHealthSnapshot = {
  checkedAt: number
  data: DependencyHealth | null
  error: boolean
  authExpired?: boolean
  loading: boolean
}

const known: DependencyStatus[] = ['ready', 'degraded', 'starting', 'disabled']

function parseStatus(value: unknown): DependencyStatus {
  // The server reports a probe that failed as "unavailable".
  if (value === 'unavailable') return 'degraded'
  return known.find((status) => status === value) ?? 'unknown'
}

function parseNonNegativeNumber(value: unknown): number | undefined {
  return typeof value === 'number' && Number.isFinite(value) && value >= 0
    ? value
    : undefined
}

function parseNonEmptyString(value: unknown): string | undefined {
  return typeof value === 'string' && value.trim().length > 0
    ? value.trim()
    : undefined
}

function parseFoundryAgentProbes(
  value: unknown,
): FoundryAgentProbe[] | undefined {
  if (!Array.isArray(value)) return undefined
  const items: FoundryAgentProbe[] = []
  for (const entry of value) {
    if (!entry || typeof entry !== 'object') continue
    const row = entry as Record<string, unknown>
    const id = parseNonEmptyString(row.id)
    const agent = parseNonEmptyString(row.agent)
    if (!id || !agent) continue
    const probe: FoundryAgentProbe = {
      id,
      agent,
      kind: parseNonEmptyString(row.kind) ?? 'hosted',
      status: parseStatus(row.status),
    }
    const elapsedMs = parseNonNegativeNumber(row.elapsed_ms)
    if (elapsedMs !== undefined) probe.elapsedMs = elapsedMs
    const errorType = parseNonEmptyString(row.error_type)
    if (errorType !== undefined) probe.errorType = errorType
    items.push(probe)
  }
  return items
}

function parseFoundryDetail(value: unknown): FoundryProbeDetail | undefined {
  if (!value || typeof value !== 'object' || Array.isArray(value))
    return undefined
  const row = value as Record<string, unknown>
  const detail: FoundryProbeDetail = {}
  const elapsedMs = parseNonNegativeNumber(row.elapsed_ms)
  if (elapsedMs !== undefined) detail.elapsedMs = elapsedMs
  const tokenMs = parseNonNegativeNumber(row.token_ms)
  if (tokenMs !== undefined) detail.tokenMs = tokenMs
  const readMs = parseNonNegativeNumber(row.read_ms)
  if (readMs !== undefined) detail.readMs = readMs
  const agents = parseFoundryAgentProbes(row.agents)
  if (agents !== undefined) detail.agents = agents
  const errorType = parseNonEmptyString(row.error_type)
  if (errorType !== undefined) detail.errorType = errorType
  return Object.keys(detail).length > 0 ? detail : undefined
}

function parseCosmosDetail(value: unknown): CosmosProbeDetail | undefined {
  if (!value || typeof value !== 'object' || Array.isArray(value))
    return undefined
  const row = value as Record<string, unknown>
  const detail: CosmosProbeDetail = {}
  const elapsedMs = parseNonNegativeNumber(row.elapsed_ms)
  if (elapsedMs !== undefined) detail.elapsedMs = elapsedMs
  const errorType = parseNonEmptyString(row.error_type)
  if (errorType !== undefined) detail.errorType = errorType
  return Object.keys(detail).length > 0 ? detail : undefined
}

function parseMcpDetail(value: unknown): McpProbeDetail | undefined {
  if (!value || typeof value !== 'object' || Array.isArray(value))
    return undefined
  const row = value as Record<string, unknown>
  const detail: McpProbeDetail = {}
  const elapsedMs = parseNonNegativeNumber(row.elapsed_ms)
  if (elapsedMs !== undefined) detail.elapsedMs = elapsedMs
  const toolCount = parseNonNegativeNumber(row.tool_count)
  if (toolCount !== undefined) detail.toolCount = toolCount
  const knowledgeMode = parseNonEmptyString(row.knowledge_mode)
  if (knowledgeMode !== undefined) detail.knowledgeMode = knowledgeMode
  if (row.search_status !== undefined) {
    detail.searchStatus = parseStatus(row.search_status)
  }
  const searchMs = parseNonNegativeNumber(row.search_ms)
  if (searchMs !== undefined) detail.searchMs = searchMs
  if (row.restricted_search_status !== undefined) {
    detail.restrictedSearchStatus = parseStatus(row.restricted_search_status)
  }
  const restrictedSearchMs = parseNonNegativeNumber(row.restricted_search_ms)
  if (restrictedSearchMs !== undefined) {
    detail.restrictedSearchMs = restrictedSearchMs
  }
  const errorType = parseNonEmptyString(row.error_type)
  if (errorType !== undefined) detail.errorType = errorType
  return Object.keys(detail).length > 0 ? detail : undefined
}

// Return the backend probe timestamp (ms) when valid, falling back to the
// browser receipt time so mocked payloads without checked_at keep working.
export function effectiveCheckedAtMs(
  health: DependencyHealthSnapshot | null,
): number | null {
  if (!health) return null
  if (health.data?.checkedAt) {
    const parsed = Date.parse(health.data.checkedAt)
    if (!Number.isNaN(parsed)) return parsed
  }
  return health.checkedAt || null
}

// While the Lab is starting, or in a preview without live connections, the
// server sends only the overall status, so each service follows it.
export function parseDependencyHealth(value: unknown): DependencyHealth {
  const record = (value ?? {}) as Record<string, unknown>
  const status = parseStatus(record.status)
  const inherited =
    status === 'starting' || status === 'disabled' ? status : 'unknown'
  const service = (item: unknown) =>
    item === undefined ? inherited : parseStatus(item)
  const result: DependencyHealth = {
    status,
    foundry: service(record.foundry),
    cosmos: service(record.cosmos),
  }
  if (record.mcp !== undefined) {
    result.mcp = parseStatus(record.mcp)
  }
  const checkedAt = parseNonEmptyString(record.checked_at)
  if (checkedAt !== undefined) {
    result.checkedAt = checkedAt
  }
  if (typeof record.probed_live === 'boolean') {
    result.probedLive = record.probed_live
  }
  const foundryDetail = parseFoundryDetail(record.foundry_detail)
  if (foundryDetail !== undefined) {
    result.foundryDetail = foundryDetail
  }
  const cosmosDetail = parseCosmosDetail(record.cosmos_detail)
  if (cosmosDetail !== undefined) {
    result.cosmosDetail = cosmosDetail
  }
  const mcpDetail = parseMcpDetail(record.mcp_detail)
  if (mcpDetail !== undefined) {
    result.mcpDetail = mcpDetail
  }
  return result
}
