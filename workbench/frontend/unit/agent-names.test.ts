import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  agentDisplayName,
  builtInSetName,
  placeTags,
  suiteDisplayName,
} from '../src/agent-names.ts'

describe('one name per agent', () => {
  it('gives every known id of a sample agent the same name', () => {
    for (const id of [
      'document-intake',
      'document-intake-prompt-agent',
      'Document intake',
    ])
      assert.equal(agentDisplayName(id), 'Document Assistant')
    assert.equal(
      agentDisplayName('foundry:document-intake-prompt-agent@2'),
      'Document Assistant v2',
    )
    assert.equal(agentDisplayName('sample-travel@3'), 'sample-travel v3')
  })

  it('keeps what tells two compared runs of one agent apart', () => {
    for (const suffix of [' · 2026-12-30 14:14', ' · 2026-12-30 14:14 (2)'])
      assert.equal(
        agentDisplayName(`document-intake-prompt-agent@2${suffix}`),
        `Document Assistant v2${suffix}`,
      )
  })

  it('keeps a person’s own agent name', () => {
    assert.equal(agentDisplayName('my-own-agent'), 'my-own-agent')
    assert.equal(
      agentDisplayName('endpoint:contoso-support'),
      'Customer endpoint: contoso-support',
    )
  })

  it('names sample suites and tags only agents found in both places', () => {
    assert.equal(
      suiteDisplayName('Document intake sample'),
      'Document Assistant sample',
    )
    assert.equal(
      builtInSetName('lab-safety-document-intake'),
      'Safety checks · Document Assistant',
    )
    const tag = placeTags([
      'document-intake',
      'foundry:document-intake-prompt-agent@9',
      'purchasing-order-assistant',
    ])
    assert.equal(tag('document-intake'), 'Runs in the Lab')
    assert.equal(
      tag('foundry:document-intake-prompt-agent@9'),
      'In your Foundry · v9',
    )
    assert.equal(tag('purchasing-order-assistant'), null)
  })
})
