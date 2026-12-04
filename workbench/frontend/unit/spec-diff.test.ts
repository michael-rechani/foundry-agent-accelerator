import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import type { AgentSpec } from '../src/agent-spec.ts'
import { diffSpecs } from '../src/spec-diff.ts'

const base: AgentSpec = {
  name: 'Renewal Checklist Helper',
  summary: 'Turns a renewal notice into a short checklist.',
  instructions:
    'List what the person must send before the renewal date.\nFlag missing signatures.',
  inputs: 'A renewal notice',
  outputs: 'A checklist',
  tools_needed: ['CRM'],
  human_decision: 'A caseworker decides eligibility.',
  closest_template: 'document-analyst',
}

describe('spec-diff', () => {
  it('reports no changes for identical specs', () => {
    const diff = diffSpecs(base, {
      ...base,
      tools_needed: [...base.tools_needed],
    })
    assert.equal(diff.hasChanges, false)
    assert.equal(diff.fieldChanges.length, 0)
    assert.equal(diff.addedLines, 0)
    assert.equal(diff.removedLines, 0)
  })

  it('captures field-level metadata changes and instruction line additions/removals', () => {
    const next: AgentSpec = {
      ...base,
      summary: 'Turns a renewal notice into a checklist with due dates.',
      tools_needed: ['CRM', 'Calendar'],
      instructions:
        'List what the person must send before the renewal date.\nCheck whether any ID is expired.\nFlag missing signatures.',
    }
    const diff = diffSpecs(base, next)
    assert.equal(diff.hasChanges, true)
    assert.deepEqual(
      diff.fieldChanges.map((change) => change.field),
      ['summary', 'tools_needed'],
    )
    assert.equal(diff.addedLines, 1)
    assert.equal(diff.removedLines, 0)
    assert.ok(
      diff.instructionLines.some(
        (line) =>
          line.kind === 'add' &&
          line.text === 'Check whether any ID is expired.',
      ),
    )
  })
})
