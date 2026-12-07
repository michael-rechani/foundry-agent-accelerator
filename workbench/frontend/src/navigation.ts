import type { View } from './ChatSidebar'
import { reviewIdFromHash } from './review-client.ts'

export const viewHashes: Record<View, string> = {
  projects: '#projects',
  library: '#library',
  explore: '#demos',
  addons: '#addons',
  chat: '#chat',
  voice: '#voice',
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
  if (hash === '#start') return 'library'
  return (
    (Object.keys(viewHashes) as View[]).find(
      (view) => viewHashes[view] === hash,
    ) ?? 'chat'
  )
}

// Views that live under the Agents destination in the sidebar.
export const libraryViews: View[] = [
  'library',
  'catalog',
  'created',
  'create',
  'explore',
]

// Breadcrumb trail for the top bar: section, then page.
export const crumbs: Record<View, [string, string]> = {
  projects: ['Workspace', 'Projects'],
  library: ['Agents', 'Library'],
  catalog: ['Agents', 'Ready to chat'],
  created: ['Agents', 'Made in this Lab'],
  explore: ['Agents', 'Guided demos'],
  addons: ['Workspace', 'Add-ons'],
  create: ['Agents', 'Create agent'],
  chat: ['Workspace', 'Chat'],
  voice: ['Workspace', 'Voice Live'],
  reviews: ['Workspace', 'Document reviews'],
  history: ['Workspace', 'Shared history'],
  operations: ['Operations', 'Overview'],
  architecture: ['Operations', 'Architecture'],
  performance: ['Operations', 'Performance'],
  log: ['Operations', 'Request log'],
}
