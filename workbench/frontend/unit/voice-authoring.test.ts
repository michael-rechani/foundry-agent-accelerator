import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import type { AgentSpec } from '../src/agent-spec.ts'
import {
  CAPABILITY_LABELS,
  MIN_CONFIDENCE,
  applyVoiceDiff,
  proposeVoiceSpecEdit,
  readSpeechResults,
} from '../src/voice-authoring.ts'

const baseSpec: AgentSpec = {
  name: 'Renewal Checklist Helper',
  summary: 'Turns a renewal notice into a short checklist.',
  instructions:
    'List what the person must send before the renewal date.\nFlag any missing signatures.',
  inputs: 'A renewal notice',
  outputs: 'A checklist',
  tools_needed: ['CRM'],
  human_decision: 'A caseworker decides eligibility.',
  closest_template: 'document-intake',
}

const speechResult = (
  transcript: string,
  isFinal = true,
  confidence?: number,
) => ({
  isFinal,
  length: 1,
  0: confidence === undefined ? { transcript } : { transcript, confidence },
})

describe('readSpeechResults', () => {
  it('joins transcripts, checks finality, and uses the lowest final confidence', () => {
    const observed = readSpeechResults([
      speechResult('rename the agent', true, 0.94),
      speechResult('to grant helper', true, 0.72),
    ])
    assert.equal(observed.transcript, 'rename the agent to grant helper')
    assert.equal(observed.allFinal, true)
    assert.equal(observed.confidence, 0.72)
  })

  it('tracks interim results without marking them final', () => {
    const observed = readSpeechResults([
      speechResult('rename the agent', true, 0.95),
      speechResult('to grant', false, 0),
    ])
    assert.equal(observed.transcript, 'rename the agent to grant')
    assert.equal(observed.allFinal, false)
    assert.equal(observed.confidence, 0.95)
  })

  it('handles results without confidence metadata', () => {
    const observed = readSpeechResults([speechResult('add rule to cite dates')])
    assert.equal(observed.transcript, 'add rule to cite dates')
    assert.equal(observed.allFinal, true)
    assert.equal(observed.confidence, undefined)
  })
})

describe('proposeVoiceSpecEdit — structured diffs and capability tags', () => {
  it('proposes a rename diff tagged Simulated without mutating the current spec', () => {
    const snapshot = structuredClone(baseSpec)
    const outcome = proposeVoiceSpecEdit(baseSpec, {
      transcript: 'Rename the agent to Grant Renewal Helper',
      confidence: 0.93,
    })
    assert.equal(outcome.status, 'proposed')
    assert.equal(outcome.changes.length, 1)
    assert.deepEqual(outcome.changes[0], {
      id: 'name-1',
      field: 'name',
      fieldLabel: 'Name',
      kind: 'replace',
      removed: 'Renewal Checklist Helper',
      added: 'Grant Renewal Helper',
      capability: 'simulated',
      capabilityLabel: CAPABILITY_LABELS.simulated,
    })
    assert.equal(outcome.proposedSpec.name, 'Grant Renewal Helper')
    assert.equal(outcome.hasConnectedRequest, false)
    assert.deepEqual(baseSpec, snapshot)
  })

  it('supports updating summary, inputs, outputs, and human decision', () => {
    const outcome = proposeVoiceSpecEdit(baseSpec, {
      transcript:
        'Change summary to Sort renewal packets cleanly; change inputs to Fictional renewal letters; change outputs to Missing document summary; change human decision to A supervisor approves every case',
      confidence: 0.91,
    })
    assert.equal(outcome.status, 'proposed')
    assert.equal(outcome.changes.length, 4)
    assert.equal(outcome.proposedSpec.summary, 'Sort renewal packets cleanly.')
    assert.equal(outcome.proposedSpec.inputs, 'Fictional renewal letters')
    assert.equal(outcome.proposedSpec.outputs, 'Missing document summary')
    assert.equal(
      outcome.proposedSpec.human_decision,
      'A supervisor approves every case.',
    )
    assert.ok(
      outcome.changes.every((change) => change.capability === 'simulated'),
    )
  })

  it('tags simulated lookups vs connected external systems honestly in a multi-clause diff', () => {
    const outcome = proposeVoiceSpecEdit(baseSpec, {
      transcript:
        'Remove CRM lookup, add simulated lookup for renewal rules, and connect to Salesforce',
      confidence: 0.92,
    })
    assert.equal(outcome.status, 'proposed')
    assert.equal(outcome.hasConnectedRequest, true)
    assert.equal(outcome.requiresHumanApproval, false)
    assert.equal(outcome.changes.length, 3)

    const [removedCrm, addedRules, addedSalesforce] = outcome.changes
    assert.equal(removedCrm.kind, 'remove')
    assert.equal(removedCrm.removed, 'CRM')
    assert.equal(removedCrm.capability, 'connected-unavailable')

    assert.equal(addedRules.kind, 'add')
    assert.equal(addedRules.added, 'renewal rules')
    assert.equal(addedRules.capability, 'simulated')
    assert.equal(addedRules.capabilityLabel, 'Built-in sample (read-only)')

    assert.equal(addedSalesforce.kind, 'add')
    assert.equal(addedSalesforce.added, 'Salesforce')
    assert.equal(addedSalesforce.capability, 'connected-unavailable')
    assert.equal(
      addedSalesforce.capabilityLabel,
      'Connected (not enabled in Lab)',
    )
    assert.match(addedSalesforce.note ?? '', /not enabled in the Lab/i)

    assert.deepEqual(outcome.proposedSpec.tools_needed, [
      'renewal rules',
      'Salesforce',
    ])
    assert.deepEqual(baseSpec.tools_needed, ['CRM'])
  })

  it('flags automatic external actions as Connected (not enabled in Lab) and rewrites them as human-reviewed drafts', () => {
    const emailOutcome = proposeVoiceSpecEdit(baseSpec, {
      transcript: 'Send email automatically when documents are missing',
      confidence: 0.9,
    })
    assert.equal(emailOutcome.status, 'proposed')
    assert.equal(emailOutcome.hasConnectedRequest, true)
    assert.equal(emailOutcome.requiresHumanApproval, true)
    assert.equal(emailOutcome.changes.length, 1)
    assert.equal(emailOutcome.changes[0].field, 'instructions')
    assert.equal(emailOutcome.changes[0].capability, 'connected-unavailable')
    assert.match(
      emailOutcome.changes[0].added ?? '',
      /Draft the email.*for a person to review.*do not send automatically/i,
    )

    const approveOutcome = proposeVoiceSpecEdit(baseSpec, {
      transcript: 'Add a rule to automatically approve eligible renewals',
      confidence: 0.89,
    })
    assert.equal(approveOutcome.status, 'proposed')
    assert.equal(approveOutcome.hasConnectedRequest, true)
    assert.equal(approveOutcome.requiresHumanApproval, true)
    assert.match(
      approveOutcome.changes[0].added ?? '',
      /for a person to decide.*do not approve automatically/i,
    )
  })

  it('keeps negative safety guardrails simulated and intact', () => {
    const outcome = proposeVoiceSpecEdit(baseSpec, {
      transcript: 'Never approve claims automatically',
      confidence: 0.94,
    })
    assert.equal(outcome.status, 'proposed')
    assert.equal(outcome.hasConnectedRequest, false)
    assert.equal(outcome.changes[0].capability, 'simulated')
    assert.equal(
      outcome.changes[0].added,
      'Never approve claims automatically.',
    )
  })

  it('adds and removes individual instruction rules without emptying required instructions', () => {
    const added = proposeVoiceSpecEdit(baseSpec, {
      transcript: 'Add a rule to cite the renewal policy section',
      confidence: 0.95,
    })
    assert.equal(added.status, 'proposed')
    assert.equal(added.changes[0].kind, 'add')
    assert.equal(added.changes[0].added, 'Cite the renewal policy section.')
    assert.ok(
      added.proposedSpec.instructions.includes(
        'Cite the renewal policy section.',
      ),
    )

    const removed = proposeVoiceSpecEdit(baseSpec, {
      transcript: 'Remove the rule about missing signatures',
      confidence: 0.95,
    })
    assert.equal(removed.status, 'proposed')
    assert.equal(removed.changes[0].kind, 'remove')
    assert.equal(removed.changes[0].removed, 'Flag any missing signatures.')
    assert.equal(
      removed.proposedSpec.instructions,
      'List what the person must send before the renewal date.',
    )

    // Removing the only remaining rule must not produce an invalid empty spec.
    const singleLineSpec = {
      ...baseSpec,
      instructions: 'List what the person must send.',
    }
    const refusedEmpty = proposeVoiceSpecEdit(singleLineSpec, {
      transcript: 'Remove the rule about what the person must send',
      confidence: 0.95,
    })
    assert.equal(refusedEmpty.status, 'no-change')
    assert.equal(refusedEmpty.reason, 'unclear')
  })

  it('applies a confirmed proposal cleanly without mutating the original spec', () => {
    const proposal = proposeVoiceSpecEdit(baseSpec, {
      transcript: 'Rename the agent to Benefit Intake Helper',
      confidence: 0.92,
    })
    assert.equal(proposal.status, 'proposed')
    const applied = applyVoiceDiff(baseSpec, proposal)
    assert.equal(applied.name, 'Benefit Intake Helper')
    assert.equal(baseSpec.name, 'Renewal Checklist Helper')
    assert.notEqual(applied.tools_needed, baseSpec.tools_needed)
  })
})

describe('proposeVoiceSpecEdit — non-destructive rejection cases', () => {
  it('leaves the spec unchanged on silence (no-speech, empty, whitespace, punctuation)', () => {
    for (const input of [
      { transcript: '', error: 'no-speech' },
      { transcript: '' },
      { transcript: '   \n\t  ' },
      { transcript: '...' },
    ]) {
      const outcome = proposeVoiceSpecEdit(baseSpec, input)
      assert.equal(outcome.status, 'no-change')
      assert.equal(outcome.reason, 'silence')
      assert.match(outcome.message, /not changed/i)
    }
  })

  it('leaves the spec unchanged on unclear or vague requests', () => {
    for (const transcript of [
      'make it better',
      'hello can you hear me',
      'um uh hmm',
      'rename the agent to something',
      'remove lookup for nonexistent service',
    ]) {
      const outcome = proposeVoiceSpecEdit(baseSpec, {
        transcript,
        confidence: 0.95,
      })
      assert.equal(outcome.status, 'no-change')
      assert.equal(outcome.reason, 'unclear')
      assert.match(outcome.message, /nothing was changed/i)
    }
  })

  it('leaves the spec unchanged on low-confidence or misheard transcripts', () => {
    const low = proposeVoiceSpecEdit(baseSpec, {
      transcript: 'Rename the agent to Wrong Title',
      confidence: MIN_CONFIDENCE - 0.3,
    })
    assert.equal(low.status, 'no-change')
    assert.equal(low.reason, 'misheard')
    assert.match(low.message, /35%/)
    assert.match(low.message, /Rename the agent to Wrong Title/)

    const zeroConfidence = proposeVoiceSpecEdit(baseSpec, {
      transcript: 'Connect to Salesforce',
      confidence: 0,
    })
    assert.equal(zeroConfidence.status, 'no-change')
    assert.equal(zeroConfidence.reason, 'misheard')

    const inaudible = proposeVoiceSpecEdit(baseSpec, {
      transcript: 'Add lookup for [inaudible] rules',
      confidence: 0.9,
    })
    assert.equal(inaudible.status, 'no-change')
    assert.equal(inaudible.reason, 'misheard')

    const garbled = proposeVoiceSpecEdit(baseSpec, {
      transcript: 'renam... blrgh zzzt',
      confidence: 0.88,
    })
    assert.equal(garbled.status, 'no-change')
    assert.equal(garbled.reason, 'misheard')
  })

  it('leaves the spec unchanged on spoken cancel, duplicate edits, or speech errors', () => {
    const spokenCancel = proposeVoiceSpecEdit(baseSpec, {
      transcript: 'Never mind',
      confidence: 0.95,
    })
    assert.equal(spokenCancel.status, 'no-change')
    assert.equal(spokenCancel.reason, 'cancelled')

    const duplicate = proposeVoiceSpecEdit(baseSpec, {
      transcript: 'Rename the agent to Renewal Checklist Helper',
      confidence: 0.95,
    })
    assert.equal(duplicate.status, 'no-change')
    assert.equal(duplicate.reason, 'unchanged')

    const aborted = proposeVoiceSpecEdit(baseSpec, {
      transcript: '',
      error: 'aborted',
    })
    assert.equal(aborted.status, 'no-change')
    assert.equal(aborted.reason, 'cancelled')
    assert.equal(aborted.message, '')

    const blocked = proposeVoiceSpecEdit(baseSpec, {
      transcript: '',
      error: 'not-allowed',
    })
    assert.equal(blocked.status, 'no-change')
    assert.equal(blocked.reason, 'error')
    assert.match(blocked.message, /blocked.*not changed/i)
  })
})
