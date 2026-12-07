import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  parseAgentSpec,
  specDefinition,
  specFileName,
  specGoal,
  stripStreamingSpec,
  validateSpec,
} from '../src/agent-spec.ts'
import { modelPlaceholder } from '../src/foundry-handoff.ts'

const spec = {
  name: 'Support Escalation Helper',
  summary: 'Triages enterprise support escalations.',
  instructions: 'Check the account tier and list what is missing.',
  inputs: 'An escalation ticket',
  outputs: 'A triage brief',
  tools_needed: ['lookup_support_account'],
  human_decision: 'A support lead approves any SLA credit.',
  closest_template: 'customer-support-escalation',
}
const reply = (body: string) =>
  `Here is the idea.\n\n\`\`\`agent-spec\n${body}\n\`\`\`\n`

describe('parseAgentSpec', () => {
  it('returns the spec and hides the block', () => {
    const parsed = parseAgentSpec(reply(JSON.stringify(spec)))
    assert.deepEqual(parsed.spec, spec)
    assert.equal(parsed.text, 'Here is the idea.')
  })

  it('uses the last valid block', () => {
    const later = { ...spec, name: 'Later' }
    const parsed = parseAgentSpec(
      reply(JSON.stringify(spec)) + reply(JSON.stringify(later)),
    )
    assert.equal(parsed.spec?.name, 'Later')
  })

  it('hides a block that is not JSON and returns no spec', () => {
    const parsed = parseAgentSpec(reply('{ not json'))
    assert.equal(parsed.spec, null)
    assert.equal(parsed.text, 'Here is the idea.')
  })

  it('returns no spec for a reply without a block', () => {
    const parsed = parseAgentSpec('What job should it do?')
    assert.equal(parsed.spec, null)
    assert.equal(parsed.text, 'What job should it do?')
  })
})

describe('validateSpec', () => {
  it('requires a name, summary, instructions and human decision', () => {
    for (const key of [
      'name',
      'summary',
      'instructions',
      'human_decision',
    ] as const) {
      assert.equal(validateSpec({ ...spec, [key]: '  ' }), null)
    }
    assert.equal(validateSpec(null), null)
    assert.equal(validateSpec([spec]), null)
  })

  it('cleans optional fields', () => {
    const cleaned = validateSpec({
      ...spec,
      tools_needed: ['a', 3, '', ' b '],
      closest_template: '',
    })
    assert.deepEqual(cleaned?.tools_needed, ['a', 'b'])
    assert.equal(cleaned?.closest_template, null)
  })

  it('caps the tool list', () => {
    const many = Array.from({ length: 30 }, (_, index) => `tool${index}`)
    assert.equal(
      validateSpec({ ...spec, tools_needed: many })?.tools_needed.length,
      10,
    )
  })
})

describe('specGoal', () => {
  it('carries the whole spec into the Create agent task description', () => {
    const goal = specGoal(spec)
    for (const part of [
      spec.summary,
      spec.inputs,
      spec.outputs,
      spec.human_decision,
      spec.instructions,
    ])
      assert.ok(goal.includes(part))
  })

  it('stays within the 1200 characters Create agent accepts', () => {
    const goal = specGoal({ ...spec, instructions: 'x'.repeat(4000) })
    assert.equal([...goal].length, 1200)
  })
})

describe('specDefinition', () => {
  it('matches the shape of a library agent definition', () => {
    const file = specDefinition(spec)
    assert.equal(file.definition.kind, 'prompt')
    assert.equal(file.definition.model, modelPlaceholder)
    assert.equal(file.definition.instructions, spec.instructions)
    assert.deepEqual(file.definition.tools, [])
    assert.equal(file.metadata.source, 'Foundry Agent Lab Agent designer')
    assert.equal(file.metadata.tools_to_connect, 'lookup_support_account')
    assert.equal(
      file.metadata.closest_library_agent,
      'customer-support-escalation',
    )
  })

  it('keeps requested lookups descriptive rather than adding unconfigured tools', () => {
    const file = specDefinition({
      ...spec,
      tools_needed: ['document retrieval / search'],
    })
    assert.deepEqual(file.definition.tools, [])
    assert.equal(file.metadata.tools_to_connect, 'document retrieval / search')
  })

  it('names the file from the agent name', () => {
    assert.equal(
      specFileName(spec),
      'support-escalation-helper.foundry-agent.json',
    )
    assert.equal(specFileName({ name: '!!!' }), 'agent.foundry-agent.json')
  })
})

describe('stripStreamingSpec', () => {
  it('keeps normal prose, inline code, and non-spec fences untouched', () => {
    assert.deepEqual(stripStreamingSpec('Use `foo` here.'), {
      text: 'Use `foo` here.',
      draftingSpec: false,
    })
    assert.deepEqual(stripStreamingSpec('Intro\n```python\nprint(1)'), {
      text: 'Intro\n```python\nprint(1)',
      draftingSpec: false,
    })
  })

  it('holds back a partial agent-spec fence prefix at line start without flicker', () => {
    assert.deepEqual(stripStreamingSpec('Here is your draft.\n```ag'), {
      text: 'Here is your draft.',
      draftingSpec: false,
    })
  })

  it('hides open and completed agent-spec blocks and flags draftingSpec', () => {
    assert.deepEqual(
      stripStreamingSpec(
        'Here is your draft.\n\n```agent-spec\n{"name":"Helper"',
      ),
      { text: 'Here is your draft.', draftingSpec: true },
    )
    assert.deepEqual(stripStreamingSpec(reply(JSON.stringify(spec))), {
      text: 'Here is the idea.',
      draftingSpec: true,
    })
  })
})
