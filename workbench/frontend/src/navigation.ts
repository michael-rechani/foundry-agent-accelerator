export const viewHashes = {
  benchmarks: '#benchmarks',
  connect: '#benchmarks/connect',
  configure: '#benchmarks/configure',
  evaluate: '#benchmarks/run',
  experiments: '#benchmarks/results',
  compare: '#benchmarks/compare',
  improve: '#benchmarks/improve',
  trends: '#benchmarks/history',
  performance: '#benchmarks/pricing',
  library: '#library',
  chat: '#chat',
  voice: '#voice',
  build: '#build',
  create: '#create',
  created: '#created',
  operations: '#operations',
  architecture: '#architecture',
  log: '#logs',
  history: '#history',
}

export type View = keyof typeof viewHashes
export type Landing = 'benchmarks' | 'chat'

const legacyViews: Partial<Record<string, View>> = {
  '#start': 'evaluate',
  '#evaluate': 'evaluate',
  '#experiments': 'experiments',
  '#trends': 'trends',
  '#performance': 'performance',
  '#troubleshoot': 'architecture',
}

export function canonicalHash(hash: string): string {
  const [base] = hash.split('?')
  const next = Object.hasOwn(legacyViews, base) ? legacyViews[base] : undefined
  return next ? viewHashes[next] + hash.slice(base.length) : hash
}

export function viewForHash(
  hash: string,
  landing: Landing = 'benchmarks',
): View {
  const base = hash.split('?')[0] ?? ''
  if (!base || base === '#') return landing
  const canonical = canonicalHash(base)
  return (
    (Object.keys(viewHashes) as View[]).find(
      (view) => viewHashes[view] === canonical,
    ) ?? 'chat'
  )
}

export function traceIdForHash(hash: string): string | null {
  const queryIndex = hash.indexOf('?')
  if (queryIndex < 0) return null
  const base = hash.slice(0, queryIndex)
  if (base !== '#architecture' && base !== '#troubleshoot') return null
  const params = new URLSearchParams(hash.slice(queryIndex + 1))
  const value = params.get('trace')?.trim()
  return value ? value : null
}

export function runIdForHash(hash: string): string {
  if (viewForHash(hash) !== 'evaluate') return ''
  const [, query] = hash.split('?')
  return new URLSearchParams(query).get('run') || ''
}

// A link to one case (and repeat) in Analyze; the failure heatmap opens that cell.
export function caseHash(caseId: string, repeat: number | null): string {
  const query = new URLSearchParams({ case: caseId })
  if (repeat !== null) query.set('repeat', String(repeat))
  return `${viewHashes.experiments}?${query}`
}

export function caseForHash(
  hash: string,
): { caseId: string; repeat: number | null } | null {
  if (viewForHash(hash) !== 'experiments') return null
  const query = new URLSearchParams(hash.split('?')[1] ?? '')
  const caseId = query.get('case')?.trim()
  if (!caseId) return null
  const repeat = Number(query.get('repeat'))
  return {
    caseId,
    repeat: Number.isInteger(repeat) && repeat > 0 ? repeat : null,
  }
}

export function runHash(runId: string): string {
  return runId
    ? `${viewHashes.evaluate}?${new URLSearchParams({ run: runId })}`
    : viewHashes.evaluate
}

export const benchmarkViews: View[] = [
  'benchmarks',
  'connect',
  'configure',
  'evaluate',
  'experiments',
  'compare',
  'improve',
  'trends',
  'performance',
]
export const tryViews: View[] = ['chat', 'voice']
export const buildViews: View[] = ['build', 'create', 'created']
// Everything that belongs to the Agent library destination. Voice Live is a
// Chat tab, so it stays out of this list.
export const libraryViews: View[] = ['library', ...buildViews]

export type NavItem =
  | 'chat'
  | 'benchmarks'
  | 'library'
  | 'architecture'
  | 'operations'
  | 'log'
  | 'history'

// The sidebar item that is highlighted for a view.
export function activeNavItem(view: View): NavItem {
  if (tryViews.includes(view)) return 'chat'
  if (benchmarkViews.includes(view)) return 'benchmarks'
  if (libraryViews.includes(view)) return 'library'
  return view as NavItem
}

// Breadcrumb trail for the top bar: section, then page.
export const crumbs: Record<View, [string, string]> = {
  benchmarks: ['Benchmarks', 'Overview'],
  connect: ['Benchmarks', 'Connect'],
  configure: ['Benchmarks', 'Configure'],
  evaluate: ['Benchmarks', 'Evaluate an agent'],
  experiments: ['Benchmarks', 'Experiments'],
  compare: ['Benchmarks', 'Compare'],
  improve: ['Benchmarks', 'Improve'],
  trends: ['Benchmarks', 'Trends'],
  performance: ['Benchmarks', 'Performance & pricing'],
  library: ['Agent library', 'Agents'],
  chat: ['Chat', 'Conversation'],
  voice: ['Chat', 'Voice Live'],
  build: ['Agent library', 'Design in plain English'],
  create: ['Agent library', 'Start from a template'],
  created: ['Agent library', 'Published agents'],
  architecture: ['Troubleshoot', 'Live map'],
  history: ['Developer tools', 'Shared history'],
  operations: ['Developer tools', 'Overview'],
  log: ['Developer tools', 'Request log'],
}
