import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { describe, it } from 'node:test'
import { demoScenarios } from '../src/demo-scenarios.ts'
import {
  parseRecordedAnswer,
  pause,
  recordedTurn,
  REVEAL_MS,
} from '../src/recorded-answer.ts'

const data = JSON.parse(
  await readFile(
    new URL('../../recorded_answers.json', import.meta.url),
    'utf8',
  ),
)
const first = data.answers[0]

// The shape the preview server sends for one recorded answer.
const served = {
  ...first,
  label: `Recorded answer from a live run on ${first.recorded_on} (served by ${first.model}). No model was called.`,
  docs_url: 'https://example.com/docs/zero-to-first-reply.md',
}

describe('recorded answers', () => {
  it('has a scenario with a sample input for every recorded answer', () => {
    assert.ok(data.answers.length > 0)
    for (const item of data.answers) {
      const scenario = demoScenarios.find(
        (entry) => entry.templateId === item.template_id,
      )
      assert.ok(scenario, `${item.template_id} has no Try example scenario`)
      assert.ok(scenario.input.trim())
    }
  })

  it('accepts a complete answer for the same example', () => {
    const answer = parseRecordedAnswer(served, first.template_id)
    assert.equal(answer?.text, first.text)
    assert.equal(answer?.caseId, first.case_id)
    assert.equal(answer?.model, first.model)
  })

  it('rejects an answer for another example or with a missing field', () => {
    assert.equal(parseRecordedAnswer(served, 'another-agent'), null)
    assert.equal(parseRecordedAnswer(null, first.template_id), null)
    for (const field of Object.keys(served)) {
      const copy: Record<string, unknown> = { ...served }
      delete copy[field]
      assert.equal(parseRecordedAnswer(copy, first.template_id), null, field)
      assert.equal(
        parseRecordedAnswer({ ...copy, [field]: '  ' }, first.template_id),
        null,
        field,
      )
    }
  })

  it('rejects a label that could pass as a live answer', () => {
    const label = 'Recorded answer from a live run.'
    assert.equal(
      parseRecordedAnswer({ ...served, label }, first.template_id),
      null,
    )
  })

  it('rejects a docs link that is not https', () => {
    for (const docs_url of [
      'http://example.com/docs',
      'javascript:alert(1)',
      'docs',
    ])
      assert.equal(
        parseRecordedAnswer({ ...served, docs_url }, first.template_id),
        null,
        docs_url,
      )
  })

  it('builds a turn that is marked recorded and has no live details', () => {
    const answer = parseRecordedAnswer(served, first.template_id)!
    const turn = recordedTurn(answer, 'A sample question')
    assert.equal(turn.question, 'A sample question')
    assert.equal(turn.result?.text, first.text)
    assert.deepEqual(turn.result?.receipts, [])
    assert.equal(turn.result?.elapsed_ms, 0)
    assert.equal(turn.recorded?.label, served.label)
    assert.equal(turn.recorded?.docsUrl, served.docs_url)
  })

  it('keeps the reveal delay under two seconds', () => {
    assert.ok(REVEAL_MS > 0 && REVEAL_MS < 2000)
  })

  it('stops waiting as soon as it is aborted', async () => {
    const controller = new AbortController()
    const started = Date.now()
    const waiting = pause(5000, controller.signal)
    controller.abort()
    await waiting
    assert.ok(Date.now() - started < 1000)
    await pause(5000, controller.signal)
  })
})
