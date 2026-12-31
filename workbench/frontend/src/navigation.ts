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
  infrastructure: '#infrastructure',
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

// A link to one case (and repeat) in Results; the failure heatmap opens that cell.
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

// The steps of a new benchmark: connect, configure, then run.
export const setupViews: View[] = ['connect', 'configure', 'evaluate']
export const benchmarkViews: View[] = [
  'benchmarks',
  ...setupViews,
  'experiments',
  'compare',
  'improve',
  'trends',
]
export const buildViews: View[] = ['build', 'create', 'created']
// Everything in the Agents group.
export const agentViews: View[] = ['library', ...buildViews]
const troubleshootPages: View[] = [
  'performance',
  'infrastructure',
  'history',
  'operations',
  'log',
]

// A sidebar destination; 'setup' is the New benchmark button.
export type NavItem =
  Exclude<View, 'connect' | 'configure' | 'evaluate' | 'improve'> | 'setup'

// The sidebar item that is highlighted for a view.
export function activeNavItem(view: View, fromCompare = false): NavItem {
  if (setupViews.includes(view)) return 'setup'
  // Improve highlights the page it was opened from.
  if (view === 'improve') return fromCompare ? 'compare' : 'experiments'
  return view as NavItem
}

// Where the section name in the breadcrumb leads.
export function sectionHome(view: View): View | null {
  if (view === 'voice') return 'chat'
  if (troubleshootPages.includes(view)) return 'architecture'
  if (agentViews.includes(view)) return view === 'library' ? null : 'library'
  if (benchmarkViews.includes(view))
    return view === 'benchmarks' ? null : 'benchmarks'
  return null
}

type Breadcrumb = [section: string, page: string, subsection?: string]
export const crumbs: Record<View, Breadcrumb> = {
  benchmarks: ['Benchmarks', 'Overview'],
  connect: ['Benchmarks', 'Connect'],
  configure: ['Benchmarks', 'Configure'],
  evaluate: ['Benchmarks', 'Evaluate an agent'],
  experiments: ['Benchmarks', 'Results'],
  compare: ['Benchmarks', 'Compare'],
  improve: ['Benchmarks', 'Improve'],
  trends: ['Benchmarks', 'Trends'],
  performance: ['Troubleshoot', 'Performance & pricing'],
  library: ['Agents', 'Browse agents'],
  chat: ['Chat', 'Conversation'],
  voice: ['Chat', 'Voice Live'],
  build: ['Agents', 'Design in plain English'],
  create: ['Agents', 'Start from a template'],
  created: ['Agents', 'Published agents'],
  architecture: ['Troubleshoot', 'Live map'],
  infrastructure: ['Troubleshoot', 'Architecture'],
  history: ['Troubleshoot', 'Shared history', 'Developer tools'],
  operations: ['Troubleshoot', 'Operations', 'Developer tools'],
  log: ['Troubleshoot', 'Request log', 'Developer tools'],
}
