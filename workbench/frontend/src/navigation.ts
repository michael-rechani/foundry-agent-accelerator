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
  log: '#logs',
  history: '#history',
}

export function viewForHash(hash: string): View {
  if (hash === '#start') return 'chat'
  if (hash === '#troubleshoot') return 'architecture'
  return (
    (Object.keys(viewHashes) as View[]).find(
      (view) => viewHashes[view] === hash,
    ) ?? 'chat'
  )
}

// Primary destinations in the 2-tab customer showcase.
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
  architecture: ['Developer tools', 'Troubleshoot'],
  performance: ['Developer tools', 'Performance & pricing'],
  log: ['Developer tools', 'Request log'],
}
