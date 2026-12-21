import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  activeNavItem,
  crumbs,
  traceIdForHash,
  viewForHash,
  viewHashes,
  type NavItem,
} from '../src/navigation.ts'

describe('workspace links', () => {
  it('round-trips every active workspace view', () => {
    for (const [view, hash] of Object.entries(viewHashes))
      assert.equal(viewForHash(hash), view)
  })

  it('keeps supported legacy links and strips trace query parameters', () => {
    assert.equal(viewForHash('#start'), 'evaluate')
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

  it('highlights one sidebar item per route and matches the breadcrumb section', () => {
    const expected: Record<string, [NavItem, string]> = {
      '#chat': ['chat', 'Chat'],
      '#voice': ['chat', 'Chat'],
      '#library': ['library', 'Agent library'],
      '#build': ['library', 'Agent library'],
      '#create': ['library', 'Agent library'],
      '#created': ['library', 'Agent library'],
      '#architecture': ['architecture', 'Troubleshoot'],
      '#troubleshoot': ['architecture', 'Troubleshoot'],
      '#evaluate': ['evaluate', 'Evaluate'],
      '#experiments': ['evaluate', 'Evaluate'],
      '#trends': ['evaluate', 'Evaluate'],
      '#performance': ['evaluate', 'Evaluate'],
      '#operations': ['operations', 'Developer tools'],
      '#logs': ['log', 'Developer tools'],
      '#history': ['history', 'Developer tools'],
    }
    for (const [hash, [item, section]] of Object.entries(expected)) {
      const view = viewForHash(hash)
      assert.equal(activeNavItem(view), item, hash)
      assert.equal(crumbs[view][0], section, hash)
    }
    assert.deepEqual(crumbs.voice, ['Chat', 'Voice Live'])
  })

  it('falls back to Chat for retired route hashes', () => {
    for (const hash of [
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

  it('opens Chat for a root, empty or unrecognized hash', () => {
    for (const hash of ['', '#', '#?query=value', '#unknown'])
      assert.equal(viewForHash(hash), 'chat', hash)
    assert.equal(viewForHash('#evaluate'), 'evaluate')
    assert.equal(viewForHash('#start?query=value'), 'evaluate')
  })
})
