// Pure keyboard and visibility rules for the trace tree, kept apart from React
// so they can be unit tested.

import type { Trace, TraceStep } from './trace-model.ts'

export type TreeKey =
  'ArrowUp' | 'ArrowDown' | 'ArrowLeft' | 'ArrowRight' | 'Home' | 'End'

export type TreeMove = {
  focusId: string
  // Set when the key also expands or collapses the focused step.
  toggle?: 'expand' | 'collapse'
}

// Steps whose ancestors are all expanded, in display order.
export function visibleSteps(
  trace: Pick<Trace, 'steps'>,
  collapsed: ReadonlySet<string>,
): TraceStep[] {
  const byId = new Map(trace.steps.map((step) => [step.id, step]))
  return trace.steps.filter((step) => {
    let parent = step.parentId ? byId.get(step.parentId) : undefined
    while (parent) {
      if (collapsed.has(parent.id)) return false
      parent = parent.parentId ? byId.get(parent.parentId) : undefined
    }
    return true
  })
}

export function nextTreeMove(
  visible: TraceStep[],
  collapsed: ReadonlySet<string>,
  currentId: string,
  key: TreeKey,
): TreeMove | null {
  const index = visible.findIndex((step) => step.id === currentId)
  if (index < 0) return visible[0] ? { focusId: visible[0].id } : null
  const current = visible[index]
  const hasChildren = current.childIds.length > 0
  switch (key) {
    case 'ArrowDown':
      return index + 1 < visible.length
        ? { focusId: visible[index + 1].id }
        : null
    case 'ArrowUp':
      return index > 0 ? { focusId: visible[index - 1].id } : null
    case 'Home':
      return { focusId: visible[0].id }
    case 'End':
      return { focusId: visible[visible.length - 1].id }
    case 'ArrowRight':
      if (!hasChildren) return null
      return collapsed.has(current.id)
        ? { focusId: current.id, toggle: 'expand' }
        : { focusId: current.childIds[0] }
    case 'ArrowLeft':
      if (hasChildren && !collapsed.has(current.id)) {
        return { focusId: current.id, toggle: 'collapse' }
      }
      return current.parentId ? { focusId: current.parentId } : null
  }
}
