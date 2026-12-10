import type { View } from './ChatSidebar'
import { reviewIdFromHash } from './review-client.ts'

export const viewHashes: Record<View, string> = {
  projects: '#projects',
  library: '#library',
  explore: '#demos',
  addons: '#addons',
  chat: '#chat',
  voice: '#voice',
  build: '#build',
  catalog: '#agents',
  operations: '#operations',
  architecture: '#architecture',
  performance: '#performance',
  log: '#logs',
  history: '#history',
  reviews: '#reviews',
  create: '#create',
  created: '#created',
}

export function viewForHash(hash: string): View {
  if (reviewIdFromHash(hash)) return 'reviews'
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

// Legacy catalog views kept reachable by direct URL hash for compatibility.
export const libraryViews: View[] = ['library', 'catalog', 'explore']

// Breadcrumb trail for the top bar: section, then page.
export const crumbs: Record<View, [string, string]> = {
  chat: ['Try an agent', 'Chat'],
  voice: ['Try an agent', 'Voice Live'],
  reviews: ['Try an agent', 'Document reviews'],
  history: ['Developer tools', 'Recent chats'],
  build: ['Build your own', 'Design in plain English'],
  create: ['Build your own', 'Start from a template'],
  created: ['Build your own', 'Published agents'],
  library: ['Try an agent', 'Agent library'],
  catalog: ['Try an agent', 'Ready agents'],
  explore: ['Try an agent', 'Guided examples'],
  projects: ['Developer tools', 'Projects'],
  addons: ['Developer tools', 'Add-ons'],
  operations: ['Developer tools', 'Overview'],
  architecture: ['Developer tools', 'Troubleshoot'],
  performance: ['Developer tools', 'Performance & pricing'],
  log: ['Developer tools', 'Request log'],
}
