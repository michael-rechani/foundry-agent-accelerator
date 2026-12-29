import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  fitsTypedForm,
  formatFor,
  parseSuiteList,
  parseSuitePreview,
  shortFingerprint,
  suiteErrorFrom,
  typedQuestions,
} from '../src/benchmarks/suites.ts'
import { FIREWALL_BLOCKED_MESSAGE, readJson } from '../src/request.ts'

const kase = (question: string, point = '') => ({
  inputs: { question },
  outputs: { expected_point: point },
  metadata: {},
})

describe('benchmark suites', () => {
  it('reads the suite list and refuses a malformed one', () => {
    const list = parseSuiteList({
      enabled: true,
      ttlDays: 30,
      limits: { maxCases: 50, maxCharacters: 1000, maxBytes: 262144 },
      suites: [
        {
          id: 'suite-0123456789ab',
          name: 'Support',
          version: 2,
          fingerprint: 'bdb34be3a1c2d4e5',
          caseCount: 6,
          expectedPointCount: 3,
          createdAt: '2026-12-20T09:00:00+00:00',
          expiresAt: '2027-01-19T09:00:00+00:00',
          versions: [2, 1],
          canChange: true,
        },
      ],
    })
    assert.equal(list.suites[0].version, 2)
    assert.equal(list.suites[0].canChange, true)
    assert.equal(list.maxCases, 50)
    assert.throws(() => parseSuiteList({ enabled: true, suites: [] }))
    assert.throws(() =>
      parseSuiteList({
        enabled: true,
        ttlDays: 30,
        limits: { maxCases: 50, maxBytes: 1 },
        suites: [{ id: 'x', version: -1 }],
      }),
    )
  })

  it('reads a preview, treating a missing expected point as none', () => {
    const preview = parseSuitePreview({
      format: 'csv',
      fingerprint: 'abc',
      cases: [
        { inputs: { question: 'Hi?' }, outputs: {}, metadata: { a: 'b' } },
      ],
    })
    assert.deepEqual(preview.cases, [
      {
        inputs: { question: 'Hi?' },
        outputs: { expected_point: '' },
        metadata: { a: 'b' },
      },
    ])
    assert.deepEqual(preview.ignoredColumns, [])
  })

  it('keeps line-numbered problems and the mapping columns from a refusal', () => {
    const error = suiteErrorFrom(
      {
        error: {
          code: 'invalid_suite',
          message: 'Line 3 has more fields than the header.',
          problems: [
            { line: 3, message: 'Line 3 has more fields than the header.' },
            'junk',
          ],
          columns: ['Prompt', 7],
          needsMapping: true,
        },
      },
      400,
    )
    assert.equal(error.code, 'invalid_suite')
    assert.deepEqual(error.problems, [
      { line: 3, message: 'Line 3 has more fields than the header.' },
    ])
    assert.deepEqual(error.columns, ['Prompt'])
    assert.equal(error.needsMapping, true)
    assert.match(suiteErrorFrom('<html>', 429).message, /Try again in a minute/)
  })

  it('says the web firewall blocked a save instead of asking to try again', async () => {
    const blocked = new Response(
      '<html><body>The request is blocked.</body></html>',
      {
        status: 403,
        headers: { 'Content-Type': 'text/html' },
      },
    )
    const error = suiteErrorFrom(await readJson(blocked), 403)
    assert.equal(error.message, FIREWALL_BLOCKED_MESSAGE)
    assert.equal(error.code, 'firewall_blocked')
    assert.match(suiteErrorFrom({}, 403).message, /could not do that/)
  })

  it('detects the format from the file name, then the text', () => {
    assert.equal(formatFor('cases.CSV', '{'), 'csv')
    assert.equal(formatFor('cases.jsonl', 'question'), 'jsonl')
    assert.equal(formatFor('', '\uFEFF  {"inputs": {}}'), 'jsonl')
    assert.equal(formatFor('', 'question,expected_point'), 'csv')
  })

  it('fills the typed form only with few, single-line questions', () => {
    const cases = [kase('One?', 'x'), kase('Two?')]
    assert.equal(fitsTypedForm(cases, 5), true)
    assert.equal(fitsTypedForm(cases, 1), false)
    assert.equal(fitsTypedForm([kase('Line one\nline two')], 5), false)
    assert.deepEqual(typedQuestions(cases), [
      { question: 'One?', expectedPoint: 'x' },
      { question: 'Two?', expectedPoint: '' },
    ])
    assert.equal(shortFingerprint('bdb34be3a1c2d4e5'), 'bdb34be3')
  })
})
