import type { View } from './ChatSidebar'

export const viewHashes: Record<View, string> = {
  library: '#library',
  chat: '#chat',
  voice: '#voice',
  build: '#build',
  create: '#create',
  created: '#created',
  operations: '#operations',
  architecture: '#architecture',
  performance: '#performance',
  experiments: '#experiments',
  trends: '#trends',
  evaluate: '#evaluate',
  log: '#logs',
  history: '#history',
}

export function viewForHash(hash: string): View {
  const base = hash.split('?')[0] ?? ''
  if (base === '#start') return 'evaluate'
  if (base === '#troubleshoot') return 'architecture'
  return (
    (Object.keys(viewHashes) as View[]).find(
      (view) => viewHashes[view] === base,
    ) ?? 'evaluate'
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

// Evaluate holds measurement: evaluate an agent, reference experiments, trends over runs, then live performance.
export const evaluateViews: View[] = [
  'evaluate',
  'experiments',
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
  | 'evaluate'
  | 'library'
  | 'architecture'
  | 'operations'
  | 'log'
  | 'history'

// The sidebar item that is highlighted for a view.
export function activeNavItem(view: View): NavItem {
  if (tryViews.includes(view)) return 'chat'
  if (evaluateViews.includes(view)) return 'evaluate'
  if (libraryViews.includes(view)) return 'library'
  return view as NavItem
}

// Breadcrumb trail for the top bar: section, then page.
export const crumbs: Record<View, [string, string]> = {
  evaluate: ['Evaluate', 'Evaluate an agent'],
  experiments: ['Evaluate', 'Experiments'],
  trends: ['Evaluate', 'Trends'],
  performance: ['Evaluate', 'Performance & pricing'],
  library: ['Agent library', 'Agents'],
  chat: ['Chat', 'Conversation'],
  voice: ['Chat', 'Voice Live'],
  build: ['Agent library', 'Design in plain English'],
  create: ['Agent library', 'Start from a template'],
  created: ['Agent library', 'Published agents'],
  architecture: ['Troubleshoot', 'Live map'],
  history: ['Developer tools', 'Recent chats'],
  operations: ['Developer tools', 'Overview'],
  log: ['Developer tools', 'Request log'],
}
