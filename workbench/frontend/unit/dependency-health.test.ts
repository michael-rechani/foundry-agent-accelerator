import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  effectiveCheckedAtMs,
  parseDependencyHealth,
} from '../src/dependency-health.ts'

describe('dependency health', () => {
  it('reads a healthy report', () => {
    assert.deepEqual(
      parseDependencyHealth({
        status: 'ready',
        foundry: 'ready',
        cosmos: 'ready',
      }),
      { status: 'ready', foundry: 'ready', cosmos: 'ready' },
    )
  })

  it('shows a failed probe as needing attention, not as unchecked', () => {
    assert.deepEqual(
      parseDependencyHealth({
        status: 'degraded',
        foundry: 'unavailable',
        cosmos: 'ready',
      }),
      { status: 'degraded', foundry: 'degraded', cosmos: 'ready' },
    )
  })

  it('lets each service follow the overall status while starting', () => {
    assert.deepEqual(parseDependencyHealth({ status: 'starting' }), {
      status: 'starting',
      foundry: 'starting',
      cosmos: 'starting',
    })
  })

  it('shows services as off in a preview without live connections', () => {
    assert.deepEqual(parseDependencyHealth({ status: 'disabled' }), {
      status: 'disabled',
      foundry: 'disabled',
      cosmos: 'disabled',
    })
  })

  it('keeps history off when only it is disabled', () => {
    assert.deepEqual(
      parseDependencyHealth({
        status: 'ready',
        foundry: 'ready',
        cosmos: 'disabled',
      }),
      { status: 'ready', foundry: 'ready', cosmos: 'disabled' },
    )
  })

  it('treats anything unrecognised as unknown', () => {
    const unknown = { status: 'unknown', foundry: 'unknown', cosmos: 'unknown' }
    assert.deepEqual(parseDependencyHealth(null), unknown)
    assert.deepEqual(parseDependencyHealth({}), unknown)
    assert.deepEqual(parseDependencyHealth('ready'), unknown)
    assert.deepEqual(
      parseDependencyHealth({ status: 'ready', foundry: 7, cosmos: [] }),
      { status: 'ready', foundry: 'unknown', cosmos: 'unknown' },
    )
  })

  it('parses live probe details, per-agent Foundry timings, MCP plane, checked_at, and probed_live', () => {
    const parsed = parseDependencyHealth({
      status: 'degraded',
      foundry: 'unavailable',
      cosmos: 'ready',
      mcp: 'ready',
      checked_at: '2026-04-17T14:32:00Z',
      probed_live: true,
      foundry_detail: {
        elapsed_ms: 142,
        token_ms: 38,
        read_ms: 104,
        error_type: 'RuntimeError',
        agents: [
          {
            id: 'finance-contract-control',
            agent: 'finance-contract-control-agent',
            kind: 'hosted',
            status: 'ready',
            elapsed_ms: 48,
          },
          {
            id: 'document-intake',
            agent: 'document-intake-agent',
            kind: 'hosted',
            status: 'unavailable',
            elapsed_ms: 56,
            error_type: 'TimeoutError',
          },
        ],
      },
      cosmos_detail: { elapsed_ms: 21 },
      mcp_detail: {
        elapsed_ms: 9,
        tool_count: 10,
        knowledge_mode: 'azure_ai_search',
        search_status: 'ready',
        search_ms: 7,
      },
    })

    assert.equal(parsed.status, 'degraded')
    assert.equal(parsed.foundry, 'degraded')
    assert.equal(parsed.cosmos, 'ready')
    assert.equal(parsed.mcp, 'ready')
    assert.equal(parsed.checkedAt, '2026-04-17T14:32:00Z')
    assert.equal(parsed.probedLive, true)
    assert.equal(parsed.foundryDetail?.elapsedMs, 142)
    assert.equal(parsed.foundryDetail?.tokenMs, 38)
    assert.equal(parsed.foundryDetail?.readMs, 104)
    assert.equal(parsed.foundryDetail?.errorType, 'RuntimeError')
    assert.equal(parsed.foundryDetail?.agents?.length, 2)
    assert.equal(parsed.foundryDetail?.agents?.[1].status, 'degraded')
    assert.equal(parsed.foundryDetail?.agents?.[1].errorType, 'TimeoutError')
    assert.equal(parsed.cosmosDetail?.elapsedMs, 21)
    assert.equal(parsed.mcpDetail?.toolCount, 10)
    assert.equal(parsed.mcpDetail?.knowledgeMode, 'azure_ai_search')
    assert.equal(parsed.mcpDetail?.searchStatus, 'ready')
    assert.equal(parsed.mcpDetail?.searchMs, 7)

    assert.equal(
      effectiveCheckedAtMs({
        checkedAt: 1_700_000_000_000,
        data: parsed,
        error: false,
        loading: false,
      }),
      Date.parse('2026-04-17T14:32:00Z'),
    )
  })
})
