export type SourceKind = 'knowledge' | 'web' | 'tool'
export type SourceClassification = 'Internal' | 'Restricted'

export type Source = {
  kind: SourceKind
  title: string
  source_id?: string | null
  domain?: string | null
  classification?: SourceClassification | null
  index_name?: string | null
  effective_date?: string | null
  url?: string | null
  tool?: string | null
  agent?: string | null
  excerpt?: string | null
}

export type SourceBadge = {
  label: string
  tone: 'internal' | 'restricted' | 'web' | 'tool'
}

const MAX_SOURCES = 32

function optionalString(value: unknown, maxLength: number): string | undefined {
  if (typeof value !== 'string') return undefined
  const trimmed = value.trim()
  if (!trimmed) return undefined
  return trimmed.length <= maxLength
    ? trimmed
    : `${trimmed.slice(0, maxLength - 1).trimEnd()}…`
}

export function safeHttpUrl(value: unknown): string | null {
  if (typeof value !== 'string') return null
  const candidate = value.trim()
  if (!candidate || candidate.length > 2048) return null
  for (let i = 0; i < candidate.length; i += 1) {
    const code = candidate.charCodeAt(i)
    if (code <= 32 || code === 127) return null
  }
  try {
    const parsed = new URL(candidate)
    if (
      (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') ||
      !parsed.hostname
    ) {
      return null
    }
    return candidate
  } catch {
    return null
  }
}

export function parseSources(value: unknown): Source[] {
  if (!Array.isArray(value)) return []
  const parsed: Source[] = []
  const seen = new Set<string>()
  for (const item of value) {
    if (!item || typeof item !== 'object' || Array.isArray(item)) continue
    const row = item as Record<string, unknown>
    const kind = row.kind
    if (kind !== 'knowledge' && kind !== 'web' && kind !== 'tool') continue
    const title = optionalString(row.title, 240)
    if (!title) continue

    const source: Source = { kind, title }
    const sourceId = optionalString(row.source_id, 64)
    const domain = optionalString(row.domain, 256)
    const indexName = optionalString(row.index_name, 128)
    const effectiveDate = optionalString(row.effective_date, 32)
    const tool = optionalString(row.tool, 128)
    const agent = optionalString(row.agent, 128)
    const excerpt = optionalString(row.excerpt, 400)

    if (kind === 'knowledge') {
      source.classification =
        row.classification === 'Restricted' ? 'Restricted' : 'Internal'
      if (sourceId) source.source_id = sourceId
      if (domain) source.domain = domain
      if (indexName) source.index_name = indexName
      if (effectiveDate) source.effective_date = effectiveDate
    } else if (kind === 'web') {
      const validatedUrl = safeHttpUrl(row.url)
      if (validatedUrl) {
        source.url = validatedUrl
      } else if (row.url !== undefined && row.url !== null) {
        // Drop citations carrying disallowed URL schemes (e.g. javascript:, data:).
        continue
      }
      if (domain) source.domain = domain
    } else {
      if (tool) source.tool = tool
      if (agent) source.agent = agent
    }
    if (excerpt) source.excerpt = excerpt

    const dedupeKey =
      kind === 'knowledge'
        ? `k:${source.source_id ?? source.title}:${source.index_name ?? ''}`
        : kind === 'web'
          ? `w:${source.url ?? source.title}`
          : `t:${source.tool ?? source.title}:${source.excerpt ?? ''}`
    if (seen.has(dedupeKey)) continue
    seen.add(dedupeKey)
    parsed.push(source)
    if (parsed.length >= MAX_SOURCES) break
  }
  return parsed
}

export function sourceScopeBadge(source: Source): SourceBadge {
  if (source.kind === 'knowledge') {
    return source.classification === 'Restricted'
      ? { label: 'Restricted', tone: 'restricted' }
      : { label: 'Internal', tone: 'internal' }
  }
  if (source.kind === 'web') {
    return { label: 'Public web', tone: 'web' }
  }
  return { label: 'Verified tool', tone: 'tool' }
}
