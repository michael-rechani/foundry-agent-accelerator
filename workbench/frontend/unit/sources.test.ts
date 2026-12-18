import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import { parseDependencyHealth } from '../src/dependency-health.ts'
import { parseSources, safeHttpUrl, sourceScopeBadge } from '../src/sources.ts'

describe('sources parsing and URL validation', () => {
  it('accepts only http and https URLs', () => {
    assert.equal(
      safeHttpUrl('https://learn.microsoft.com/en-us/azure/ai-foundry/'),
      'https://learn.microsoft.com/en-us/azure/ai-foundry/',
    )
    assert.equal(
      safeHttpUrl('http://example.com/policy'),
      'http://example.com/policy',
    )
    assert.equal(safeHttpUrl('javascript:alert(1)'), null)
    assert.equal(safeHttpUrl('data:text/html,<h1>x</h1>'), null)
    assert.equal(safeHttpUrl('file:///etc/passwd'), null)
    assert.equal(safeHttpUrl('https://example.com/bad url'), null)
    assert.equal(safeHttpUrl(''), null)
  })

  it('parses knowledge, web, and tool sources while dropping unsafe links and duplicates', () => {
    const sources = parseSources([
      {
        kind: 'knowledge',
        title: 'Executive Variance Override',
        source_id: 'KB-FIN-R01',
        classification: 'Restricted',
        index_name: 'finance-restricted',
        effective_date: '2026-02-01',
        excerpt: 'Requires dual signature.',
      },
      {
        kind: 'knowledge',
        title: 'Duplicate Restricted',
        source_id: 'KB-FIN-R01',
        classification: 'Restricted',
        index_name: 'finance-restricted',
      },
      {
        kind: 'knowledge',
        title: 'Support SLA Policy',
        source_id: 'KB-SUP-001',
        classification: 'Internal',
        index_name: 'policy-guidance',
      },
      {
        kind: 'web',
        title: 'Microsoft Foundry',
        url: 'https://learn.microsoft.com/azure/ai-foundry/',
        domain: 'learn.microsoft.com',
      },
      {
        kind: 'web',
        title: 'Blocked XSS link',
        url: 'javascript:alert(1)',
      },
      {
        kind: 'tool',
        title: 'Lookup support account',
        tool: 'lookup_support_account',
        agent: 'customer-support-escalation-agent',
        excerpt: 'customer id: ACCT-4091',
      },
    ])

    assert.equal(sources.length, 4)
    assert.deepEqual(sourceScopeBadge(sources[0]), {
      label: 'Restricted',
      tone: 'restricted',
    })
    assert.deepEqual(sourceScopeBadge(sources[1]), {
      label: 'Internal',
      tone: 'internal',
    })
    assert.deepEqual(sourceScopeBadge(sources[2]), {
      label: 'Public web',
      tone: 'web',
    })
    assert.deepEqual(sourceScopeBadge(sources[3]), {
      label: 'Verified tool',
      tone: 'tool',
    })
  })

  it('caps parsed sources at 32 items', () => {
    const many = Array.from({ length: 40 }, (_, i) => ({
      kind: 'knowledge',
      source_id: `KB-${i}`,
      title: `Policy ${i}`,
      classification: 'Internal',
    }))
    assert.equal(parseSources(many).length, 32)
  })
})

describe('restricted AI Search dependency health parsing', () => {
  it('parses restricted_search_status and restricted_search_ms on mcp_detail', () => {
    const health = parseDependencyHealth({
      status: 'ready',
      foundry: 'ready',
      cosmos: 'ready',
      mcp: 'ready',
      mcp_detail: {
        elapsed_ms: 42,
        tool_count: 14,
        knowledge_mode: 'azure_ai_search',
        search_status: 'ready',
        search_ms: 19,
        restricted_search_status: 'ready',
        restricted_search_ms: 23,
      },
    })
    assert.equal(health.mcpDetail?.searchStatus, 'ready')
    assert.equal(health.mcpDetail?.searchMs, 19)
    assert.equal(health.mcpDetail?.restrictedSearchStatus, 'ready')
    assert.equal(health.mcpDetail?.restrictedSearchMs, 23)
  })
})
