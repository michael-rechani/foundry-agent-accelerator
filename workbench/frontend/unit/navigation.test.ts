import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import { viewForHash, viewHashes } from '../src/navigation.ts'

describe('workspace links', () => {
  it('round-trips every active workspace view', () => {
    for (const [view, hash] of Object.entries(viewHashes))
      assert.equal(viewForHash(hash), view)
  })

  it('keeps supported legacy links', () => {
    assert.equal(viewForHash('#start'), 'chat')
    assert.equal(viewForHash('#build'), 'build')
    assert.equal(viewForHash('#troubleshoot'), 'architecture')
  })

  it('falls back to Chat for retired route hashes', () => {
    for (const hash of [
      '#library',
      '#demos',
      '#agents',
      '#reviews',
      '#projects',
      '#addons',
      '#review-12345678-1234-1234-1234-123456789abc',
    ]) {
      assert.equal(viewForHash(hash), 'chat', hash)
    }
  })

  it('opens Chat for an empty or unrecognized hash', () => {
    assert.equal(viewForHash(''), 'chat')
    assert.equal(viewForHash('#unknown'), 'chat')
  })
})
