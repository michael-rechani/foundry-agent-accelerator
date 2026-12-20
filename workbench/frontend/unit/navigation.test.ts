import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  crumbs,
  traceIdForHash,
  viewForHash,
  viewHashes,
} from '../src/navigation.ts'

describe('workspace links', () => {
  it('round-trips every active workspace view', () => {
    for (const [view, hash] of Object.entries(viewHashes))
      assert.equal(viewForHash(hash), view)
  })

  it('keeps supported legacy links and strips trace query parameters', () => {
    assert.equal(viewForHash('#start'), 'experiments')
    assert.equal(viewForHash('#build'), 'build')
    assert.equal(viewForHash('#troubleshoot'), 'architecture')
    assert.equal(viewForHash('#architecture?trace=req-42'), 'architecture')
    assert.equal(viewForHash('#troubleshoot?trace=ref%2099'), 'architecture')
  })

  it('parses deep-link trace targets on #architecture and #troubleshoot only', () => {
    assert.equal(traceIdForHash('#architecture?trace=req-42'), 'req-42')
    assert.equal(
      traceIdForHash('#troubleshoot?trace=azure-ref-7'),
      'azure-ref-7',
    )
    assert.equal(traceIdForHash('#architecture?trace='), null)
    assert.equal(traceIdForHash('#architecture'), null)
    assert.equal(traceIdForHash('#chat?trace=req-42'), null)
  })

  it('promotes Troubleshoot breadcrumb to primary navigation', () => {
    assert.deepEqual(crumbs.architecture, ['Troubleshoot', 'Live map'])
  })

  it('falls back to Evaluate for retired route hashes', () => {
    for (const hash of [
      '#demos',
      '#agents',
      '#reviews',
      '#projects',
      '#addons',
      '#review-12345678-1234-1234-1234-123456789abc',
    ]) {
      assert.equal(viewForHash(hash), 'experiments', hash)
    }
  })

  it('opens Evaluate for an empty or unrecognized hash', () => {
    assert.equal(viewForHash(''), 'experiments')
    assert.equal(viewForHash('#unknown'), 'experiments')
  })
})
