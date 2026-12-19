import type { View } from './ChatSidebar'

export const viewHashes: Record<View, string> = {
  chat: '#chat',
  voice: '#voice',
  build: '#build',
  create: '#create',
  created: '#created',
  operations: '#operations',
  architecture: '#architecture',
  performance: '#performance',
  experiments: '#experiments',
  log: '#logs',
  history: '#history',
}

export function viewForHash(hash: string): View {
  const base = hash.split('?')[0] ?? ''
  if (base === '#start') return 'chat'
  if (base === '#troubleshoot') return 'architecture'
  return (
    (Object.keys(viewHashes) as View[]).find(
      (view) => viewHashes[view] === base,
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

// Primary destinations in the customer showcase.
export const tryViews: View[] = ['chat', 'voice']
export const buildViews: View[] = ['build', 'create', 'created']

// Breadcrumb trail for the top bar: section, then page.
export const crumbs: Record<View, [string, string]> = {
  chat: ['Try an agent', 'Chat'],
  voice: ['Try an agent', 'Voice Live'],
  history: ['Developer tools', 'Recent chats'],
  build: ['Build your own', 'Design in plain English'],
  create: ['Build your own', 'Start from a template'],
  created: ['Build your own', 'Published agents'],
  operations: ['Developer tools', 'Overview'],
  architecture: ['Troubleshoot', 'Live map'],
  performance: ['Developer tools', 'Performance & pricing'],
  experiments: ['Developer tools', 'Experiments'],
  log: ['Developer tools', 'Request log'],
}
