import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  AUTO_AGENT_ID,
  AUTO_ROUTE_DESCRIPTION,
  AUTO_ROUTE_STARTERS,
  autoRouteStarters,
  buildAutoRouteAgent,
  isAutoRouteId,
  parseRoutingInfo,
  parseRoutingStatus,
  routingPillText,
  routingStatusLabel,
  validAutoRoute,
} from '../src/auto-route.ts'
import { requestPayload } from '../src/chat-helpers.ts'
import type { Agent, Config } from '../src/workspace-config.ts'

const specialistA: Agent = {
  id: 'finance-contract-control',
  label: 'Finance & contract control',
  category: 'Check a billing variance',
  description: 'Check a vendor invoice against contract terms.',
  agent: 'finance-contract-control',
  tools: {},
  prompts: [{ label: 'Check invoice', text: 'Check INV-1' }],
}

const specialistB: Agent = {
  id: 'document-intake',
  label: 'Document & form extraction',
  category: 'Extract form fields',
  description: 'Extract fields from a form.',
  agent: 'document-intake',
  tools: {},
  prompts: [{ label: 'Extract fields', text: 'Extract FORM-1' }],
}

const coordinator: Agent = {
  id: 'customer-support-escalation',
  label: 'Support escalation triage',
  category: 'Triage an escalation',
  description: 'Coordinates support triage and escalation helpers.',
  agent: 'customer-support-escalation',
  tools: { inspect_invoice: 'finance-contract-control' },
  prompts: [{ label: 'Full review', text: 'Review everything' }],
}

const purchasing: Agent = {
  id: 'purchasing-order-assistant',
  label: 'Purchasing & Orders',
  category: 'Chat & Voice',
  description: 'Checks catalog prices, bulk discounts, and approvals.',
  agent: 'purchasing-order-assistant',
  tools: {},
  prompts: [{ label: 'Quote chairs', text: 'Quote CAT-DEMO-101' }],
}

function baseConfig(overrides: Partial<Config> = {}): Config {
  return {
    title: 'Foundry Agent Lab',
    mode: 'private',
    agents: [coordinator, specialistA, specialistB],
    default_agent: 'customer-support-escalation',
    auto_route: {
      enabled: true,
      id: 'auto',
      label: 'Auto-route',
      targets: ['finance-contract-control', 'document-intake'],
    },
    max_characters: 20000,
    max_request_bytes: 65536,
    max_history_turns: 8,
    request_timeout_ms: 90000,
    history_enabled: true,
    retention_days: 30,
    ...overrides,
  }
}

describe('validAutoRoute', () => {
  const knownIds = new Set([coordinator.id, specialistA.id, specialistB.id])

  it('accepts valid enabled, disabled, and omitted auto_route metadata', () => {
    assert.equal(validAutoRoute(baseConfig().auto_route, knownIds), true)
    assert.equal(
      validAutoRoute(
        { enabled: false, id: 'auto', label: 'Auto-route', targets: [] },
        knownIds,
      ),
      true,
    )
    assert.equal(validAutoRoute(undefined, knownIds), true)
  })

  it('rejects enabled auto_route with fewer than two visible targets or unknown IDs', () => {
    assert.equal(
      validAutoRoute(
        {
          enabled: true,
          id: 'auto',
          label: 'Auto-route',
          targets: ['finance-contract-control'],
        },
        knownIds,
      ),
      false,
    )
    assert.equal(
      validAutoRoute(
        {
          enabled: true,
          id: 'auto',
          label: 'Auto-route',
          targets: ['finance-contract-control', 'hidden-specialist'],
        },
        knownIds,
      ),
      false,
    )
  })
})

describe('auto-route helpers', () => {
  it('builds a synthetic Auto-route descriptor with combined specialist starters when enabled', () => {
    const agent = buildAutoRouteAgent(baseConfig())
    assert.ok(agent)
    assert.equal(agent.id, AUTO_AGENT_ID)
    assert.equal(agent.label, 'Auto-route')
    assert.equal(agent.description, AUTO_ROUTE_DESCRIPTION)
    assert.equal(isAutoRouteId(agent.id), true)
    assert.equal(isAutoRouteId('finance-contract-control'), false)
    assert.deepEqual(
      agent.prompts.map((item) => item.label),
      ['Check invoice', 'Extract fields'],
    )
    assert.match(agent.guidance?.delegation ?? '', /Finance & contract control/)
    assert.match(agent.guidance?.delegation ?? '', /Document & form extraction/)
  })

  it('returns undefined when auto_route is disabled or missing', () => {
    assert.equal(
      buildAutoRouteAgent(
        baseConfig({
          auto_route: {
            enabled: false,
            id: 'auto',
            label: 'Auto-route',
            targets: [],
          },
        }),
      ),
      undefined,
    )
    assert.equal(buildAutoRouteAgent(null), undefined)
  })

  it('parses SSE routing and routed status events cleanly', () => {
    const routing = parseRoutingStatus({
      phase: 'routing',
      detail: 'Choosing the best specialist...',
    })
    assert.deepEqual(routing, {
      phase: 'routing',
      detail: 'Choosing the best specialist...',
    })
    assert.equal(routingStatusLabel(routing!), 'Finding the right specialist…')

    const routed = parseRoutingStatus({
      phase: 'routed',
      agent_id: 'finance-contract-control',
      agent_label: 'Finance & contract control',
      fallback: false,
      elapsed_ms: 42,
    })
    assert.deepEqual(routed, {
      phase: 'routed',
      agent_id: 'finance-contract-control',
      agent_label: 'Finance & contract control',
      fallback: false,
      elapsed_ms: 42,
    })
    assert.equal(
      routingStatusLabel(routed!),
      'Routing to Finance & contract control…',
    )

    const fallback = parseRoutingStatus({
      phase: 'routed',
      agent_id: 'customer-support-escalation',
      agent_label: 'Support escalation triage',
      fallback: true,
      elapsed_ms: 95,
    })
    assert.equal(
      routingStatusLabel(fallback!),
      'Handing off to Support escalation triage…',
    )

    assert.equal(
      parseRoutingStatus({ stage: 'tool', tool: 'inspect_invoice' }),
      null,
    )
  })

  it('validates completed turn routing metadata and formats pill text without internal model names', () => {
    const direct = parseRoutingInfo({
      mode: 'auto',
      target_agent_id: 'finance-contract-control',
      target_label: 'Finance & contract control',
      fallback: false,
      triage_ms: 38.4,
    })
    assert.deepEqual(direct, {
      mode: 'auto',
      target_agent_id: 'finance-contract-control',
      target_label: 'Finance & contract control',
      fallback: false,
      triage_ms: 38,
    })
    assert.equal(
      routingPillText(direct!),
      'Routed to Finance & contract control',
    )

    const fallback = parseRoutingInfo({
      mode: 'auto',
      target_agent_id: 'customer-support-escalation',
      target_label: 'Support escalation triage',
      fallback: true,
      triage_ms: 120,
    })
    assert.equal(
      routingPillText(fallback!),
      'Handed off to Support escalation triage',
    )

    const clarify = parseRoutingInfo({
      mode: 'auto',
      action: 'clarify',
      target_agent_id: 'auto',
      target_label: 'Clarification needed',
      fallback: false,
      triage_ms: 25,
    })
    assert.equal(clarify?.action, 'clarify')
    assert.equal(routingPillText(clarify!), 'Asked for clarification')

    const clarifyStatus = parseRoutingStatus({
      phase: 'routed',
      action: 'clarify',
      agent_id: 'auto',
      agent_label: 'Clarification needed',
      fallback: false,
      elapsed_ms: 25,
    })
    assert.equal(
      routingStatusLabel(clarifyStatus!),
      'Asking a clarifying question…',
    )

    const multi = parseRoutingInfo({
      mode: 'auto',
      action: 'multi',
      target_agent_id: 'document-intake',
      target_label: 'Document & form extraction + Finance & contract control',
      target_agent_ids: ['document-intake', 'finance-contract-control'],
      target_labels: [
        'Document & form extraction',
        'Finance & contract control',
      ],
      fallback: false,
      triage_ms: 52,
    })
    assert.equal(multi?.action, 'multi')
    assert.deepEqual(multi?.target_agent_ids, [
      'document-intake',
      'finance-contract-control',
    ])
    assert.equal(
      routingPillText(multi!),
      'Coordinated: Document & form extraction + Finance & contract control',
    )

    const multiStatus = parseRoutingStatus({
      phase: 'routed',
      action: 'multi',
      agent_id: 'document-intake',
      agent_label: 'Document & form extraction + Finance & contract control',
      agent_ids: ['document-intake', 'finance-contract-control'],
      fallback: false,
      elapsed_ms: 52,
    })
    assert.equal(
      routingStatusLabel(multiStatus!),
      'Consulting Document & form extraction + Finance & contract control…',
    )

    assert.equal(parseRoutingInfo({ mode: 'explicit' }), undefined)
    assert.equal(parseRoutingInfo(null), undefined)
  })

  it('sends agent_id "auto" without a model override in requestPayload', () => {
    const { payload } = requestPayload({
      turns: [],
      input: 'Check APP-1',
      selected: AUTO_AGENT_ID,
      thread: undefined,
    })
    const body = JSON.parse(payload) as Record<string, unknown>
    assert.equal(body.agent_id, 'auto')
    assert.equal(body.input, 'Check APP-1')
    assert.equal('model' in body, false)
  })
})

describe('autoRouteStarters', () => {
  it('returns all three starters when all four flagship targets are enabled', () => {
    const fullConfig = baseConfig({
      agents: [coordinator, specialistA, specialistB, purchasing],
      auto_route: {
        enabled: true,
        id: 'auto',
        label: 'Auto-route',
        targets: [
          'customer-support-escalation',
          'finance-contract-control',
          'document-intake',
          'purchasing-order-assistant',
        ],
      },
    })
    const starters = autoRouteStarters(fullConfig)
    assert.equal(starters.length, AUTO_ROUTE_STARTERS.length)
    assert.deepEqual(
      starters.map((item) => item.label),
      [
        'Cross-team: outage + billing',
        'Check a bulk order quote',
        'Summarize a vendor memo',
      ],
    )
    assert.equal(starters[0].multi, true)
    assert.ok(starters[0].text.length <= 400)
    for (const starter of starters) {
      assert.doesNotMatch(
        `${starter.label} ${starter.text}`,
        /\b(fictional|made-up|contoso|test)\b/i,
      )
    }
  })

  it('filters out starters whose required specialists are missing from targets', () => {
    const subset = autoRouteStarters(baseConfig())
    assert.deepEqual(
      subset.map((item) => item.label),
      ['Summarize a vendor memo'],
    )
  })

  it('returns an empty list when auto_route is disabled or targets match no starters', () => {
    assert.deepEqual(autoRouteStarters(null), [])
    assert.deepEqual(
      autoRouteStarters(
        baseConfig({
          auto_route: {
            enabled: false,
            id: 'auto',
            label: 'Auto-route',
            targets: [],
          },
        }),
      ),
      [],
    )
    const customA: Agent = { ...specialistA, id: 'custom-alpha' }
    const customB: Agent = { ...specialistB, id: 'custom-beta' }
    assert.deepEqual(
      autoRouteStarters(
        baseConfig({
          agents: [customA, customB],
          auto_route: {
            enabled: true,
            id: 'auto',
            label: 'Auto-route',
            targets: ['custom-alpha', 'custom-beta'],
          },
        }),
      ),
      [],
    )
  })
})
