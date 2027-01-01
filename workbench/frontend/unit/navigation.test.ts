import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  activeNavItem,
  canonicalHash,
  caseForHash,
  caseHash,
  crumbs,
  sectionHome,
  traceIdForHash,
  viewForHash,
  viewHashes,
  type NavItem,
} from '../src/navigation.ts'

describe('workspace links', () => {
  it('links Improve to one case and repeat in Results', () => {
    const hash = caseHash('your-question-2', 3)
    assert.equal(viewForHash(hash), 'experiments')
    assert.deepEqual(caseForHash(hash), {
      caseId: 'your-question-2',
      repeat: 3,
    })
    assert.deepEqual(caseForHash(caseHash('a b&c', null)), {
      caseId: 'a b&c',
      repeat: null,
    })
    assert.equal(caseForHash('#benchmarks/improve?case=x'), null)
    assert.deepEqual(caseForHash('#benchmarks/results?case=x&repeat=0'), {
      caseId: 'x',
      repeat: null,
    })
  })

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

  it('canonicalizes legacy benchmark links without changing their query or unrelated links', () => {
    for (const [hash, view] of [
      ['#start', 'evaluate'],
      ['#evaluate', 'evaluate'],
      ['#experiments', 'experiments'],
      ['#trends', 'trends'],
      ['#performance', 'performance'],
    ] as const) {
      assert.equal(
        canonicalHash(`${hash}?ref=x%20y`),
        `${viewHashes[view]}?ref=x%20y`,
      )
      assert.equal(viewForHash(hash), view)
    }
    assert.equal(
      canonicalHash('#troubleshoot?trace=req-42'),
      '#architecture?trace=req-42',
    )
    assert.equal(canonicalHash('#chat?ref=a'), '#chat?ref=a')
    assert.equal(canonicalHash('#constructor'), '#constructor')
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

  it('keeps every old and current bookmark opening the same page', () => {
    for (const [hash, view] of [
      ['#benchmarks', 'benchmarks'],
      ['#benchmarks/connect', 'connect'],
      ['#benchmarks/configure', 'configure'],
      ['#benchmarks/run', 'evaluate'],
      ['#benchmarks/results', 'experiments'],
      ['#benchmarks/compare', 'compare'],
      ['#benchmarks/improve', 'improve'],
      ['#benchmarks/history', 'trends'],
      ['#benchmarks/pricing', 'performance'],
      ['#benchmarks/results?case=a&repeat=2', 'experiments'],
      ['#library', 'library'],
      ['#created', 'created'],
      ['#voice', 'voice'],
      ['#logs', 'log'],
      ['#infrastructure', 'infrastructure'],
    ] as const)
      assert.equal(viewForHash(hash), view, hash)
  })

  it('sends the breadcrumb section back to that section', () => {
    assert.equal(sectionHome('voice'), 'chat')
    assert.equal(sectionHome('performance'), 'architecture')
    assert.equal(sectionHome('architecture'), null)
    assert.equal(sectionHome('history'), 'chat')
    for (const hash of ['#infrastructure', '#operations', '#logs'])
      assert.equal(sectionHome(viewForHash(hash)), 'architecture', hash)
    assert.equal(sectionHome('created'), 'library')
    assert.equal(sectionHome('experiments'), 'benchmarks')
    assert.equal(sectionHome('evaluate'), 'benchmarks')
    assert.equal(sectionHome('benchmarks'), null)
    assert.equal(sectionHome('chat'), null)
  })

  it('highlights one sidebar item per route and matches the breadcrumb section', () => {
    const expected: Record<string, [NavItem, string]> = {
      '#chat': ['chat', 'Chat'],
      '#voice': ['voice', 'Chat'],
      '#library': ['library', 'Agents'],
      '#build': ['build', 'Agents'],
      '#create': ['create', 'Agents'],
      '#created': ['created', 'Agents'],
      '#architecture': ['architecture', 'Troubleshoot'],
      '#troubleshoot': ['architecture', 'Troubleshoot'],
      '#infrastructure': ['infrastructure', 'Troubleshoot'],
      '#benchmarks': ['benchmarks', 'Benchmarks'],
      '#benchmarks/connect': ['setup', 'Benchmarks'],
      '#benchmarks/configure': ['setup', 'Benchmarks'],
      '#benchmarks/run': ['setup', 'Benchmarks'],
      '#benchmarks/results': ['experiments', 'Benchmarks'],
      '#benchmarks/compare': ['compare', 'Benchmarks'],
      '#benchmarks/improve': ['experiments', 'Benchmarks'],
      '#benchmarks/history': ['trends', 'Benchmarks'],
      '#benchmarks/pricing': ['performance', 'Troubleshoot'],
      '#operations': ['operations', 'Troubleshoot'],
      '#logs': ['log', 'Troubleshoot'],
      '#history': ['history', 'Chat'],
    }
    for (const [hash, [item, section]] of Object.entries(expected)) {
      const view = viewForHash(hash)
      assert.equal(activeNavItem(view), item, hash)
      assert.equal(crumbs[view][0], section, hash)
    }
    assert.deepEqual(crumbs.voice, ['Chat', 'Voice Live'])
    assert.deepEqual(crumbs.history, ['Chat', 'Shared history'])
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

  it('opens Chat by default and lets Benchmarks override only an empty hash', () => {
    for (const hash of ['', '#', '#?query=value']) {
      assert.equal(viewForHash(hash), 'chat', hash)
      assert.equal(viewForHash(hash, 'benchmarks'), 'benchmarks', hash)
    }
    assert.equal(viewForHash('#unknown', 'benchmarks'), 'chat')
    assert.equal(viewForHash('#chat', 'benchmarks'), 'chat')
    assert.equal(viewForHash('#start?query=value', 'benchmarks'), 'evaluate')
  })
})
