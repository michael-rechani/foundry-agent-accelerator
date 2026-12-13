import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  clarifyFollowUps,
  followUpsFor,
  type ClarifySpecialist,
} from '../src/follow-ups.ts'

describe('followUpsFor', () => {
  it('returns three guided follow-ups for every flagship agent with or without the library prefix', () => {
    const flagshipIds = [
      'customer-support-escalation',
      'finance-contract-control',
      'document-intake',
      'purchasing-order-assistant',
    ]
    for (const id of flagshipIds) {
      const bare = followUpsFor(id)
      const prefixed = followUpsFor(`library-${id}`)
      assert.equal(bare.length, 3, `expected 3 follow-ups for ${id}`)
      assert.deepEqual(bare, prefixed)
    }
  })

  it('includes Document Assistant extraction, gap-check, and unsent handoff follow-ups', () => {
    const chips = followUpsFor('document-intake')
    assert.deepEqual(
      chips.map((item) => item.label),
      [
        'Return as clean JSON',
        'What is still missing?',
        'Draft a handoff note',
      ],
    )
    assert.match(chips[0].text, /JSON/i)
    assert.match(chips[0].text, /null/i)
    assert.match(chips[2].text, /UNSENT DRAFT/)
  })

  it('returns an empty list for unknown or missing agent IDs', () => {
    assert.deepEqual(followUpsFor(undefined), [])
    assert.deepEqual(followUpsFor(''), [])
    assert.deepEqual(followUpsFor('created-custom-agent'), [])
  })
})

describe('clarifyFollowUps', () => {
  const agents: ClarifySpecialist[] = [
    {
      id: 'auto',
      label: 'Auto-route',
      description: 'Routes automatically',
      prompts: [],
    },
    {
      id: 'agent-designer',
      label: 'Agent Designer',
      description: 'Designs agents',
      prompts: [],
    },
    {
      id: 'document-intake',
      label: 'Document Assistant',
      description: 'Extracts grounded fields.',
      prompts: [{ label: 'Extract', text: 'Pull key fields from this memo.' }],
    },
    {
      id: 'finance-contract-control',
      label: 'Finance & Billing',
      description: 'Checks statements.',
      prompts: [],
    },
  ]

  it('skips synthetic agents and filters to the configured targets', () => {
    assert.deepEqual(
      clarifyFollowUps(agents, ['document-intake', 'finance-contract-control']),
      [
        {
          label: 'Document Assistant',
          text: 'Pull key fields from this memo.',
        },
        {
          label: 'Finance & Billing',
          text: 'Help me with Finance & Billing: Checks statements.',
        },
      ],
    )
  })
})
