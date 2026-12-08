// Structured field and instruction line diff between two AgentSpec revisions.
// Uses erasable TypeScript only so `node --test` can import it directly.

import type { AgentSpec } from './agent-spec.ts'
import { lineDiff, type DiffLine } from './design-loop-client.ts'

export type FieldDiff = {
  field:
    | 'name'
    | 'summary'
    | 'inputs'
    | 'outputs'
    | 'human_decision'
    | 'tools_needed'
    | 'closest_template'
  label: string
  before: string
  after: string
}

export type SpecDiff = {
  fieldChanges: FieldDiff[]
  instructionLines: DiffLine[]
  addedLines: number
  removedLines: number
  hasChanges: boolean
}

const fieldEntries: {
  field: FieldDiff['field']
  label: string
  read: (spec: AgentSpec) => string
}[] = [
  { field: 'name', label: 'Name', read: (spec) => spec.name },
  { field: 'summary', label: 'Summary', read: (spec) => spec.summary },
  { field: 'inputs', label: 'Takes in', read: (spec) => spec.inputs },
  { field: 'outputs', label: 'Returns', read: (spec) => spec.outputs },
  {
    field: 'human_decision',
    label: 'A person decides',
    read: (spec) => spec.human_decision,
  },
  {
    field: 'tools_needed',
    label: 'Tools to connect',
    read: (spec) => spec.tools_needed.join(', '),
  },
  {
    field: 'closest_template',
    label: 'Closest library blueprint',
    read: (spec) => spec.closest_template ?? '',
  },
]

export function diffSpecs(before: AgentSpec, after: AgentSpec): SpecDiff {
  const fieldChanges: FieldDiff[] = []
  for (const entry of fieldEntries) {
    const prev = entry.read(before).trim()
    const next = entry.read(after).trim()
    if (prev !== next) {
      fieldChanges.push({
        field: entry.field,
        label: entry.label,
        before: prev,
        after: next,
      })
    }
  }
  const normalizedBefore = before.instructions.replace(/\r\n?/g, '\n')
  const normalizedAfter = after.instructions.replace(/\r\n?/g, '\n')
  const instructionLines =
    normalizedBefore === normalizedAfter
      ? normalizedBefore
          .split('\n')
          .map((text): DiffLine => ({ kind: 'same', text }))
      : lineDiff(before.instructions, after.instructions)
  let addedLines = 0
  let removedLines = 0
  for (const line of instructionLines) {
    if (line.kind === 'add') addedLines += 1
    else if (line.kind === 'remove') removedLines += 1
  }
  return {
    fieldChanges,
    instructionLines,
    addedLines,
    removedLines,
    hasChanges: fieldChanges.length > 0 || addedLines > 0 || removedLines > 0,
  }
}
