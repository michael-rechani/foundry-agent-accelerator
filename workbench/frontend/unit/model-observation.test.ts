import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  distinctReportedModels,
  formatModelRoutingBadge,
  parseModelObservation,
  readModelObservation,
  summarizeConversationRouting,
} from '../src/model-observation.ts'

const usage = {
  input_tokens: 100,
  output_tokens: 20,
  total_tokens: 120,
  cached_tokens: 0,
  reasoning_tokens: null,
}
const call = {
  reported_model: 'gpt-4.1',
  model_status: 'reported',
  usage,
}
const observation = {
  deployment: 'model-router',
  calls: [
    call,
    { reported_model: null, model_status: 'not_reported', usage: null },
    { reported_model: null, model_status: 'invalid', usage: null },
  ],
}

describe('conversation routing', () => {
  it('distinguishes no replies from a reply without a reported model', () => {
    assert.deepEqual(summarizeConversationRouting('model-router', []), {
      summary: 'See which model answers',
      replies: [],
    })
    const result = summarizeConversationRouting('model-router', [
      {},
      {
        model_observation: {
          deployment: 'model-router',
          calls: [{ ...call, reported_model: 'model-router' }],
        },
      },
    ])
    assert.equal(result.summary, 'not reported (last reply)')
    assert.deepEqual(
      result.replies.map((reply) =>
        reply.kind === 'single' ? reply.answeringModel : null,
      ),
      ['not reported', 'not reported'],
    )
  })

  it('credits the final answer and lists earlier models separately', () => {
    const result = summarizeConversationRouting('model-router', [
      {
        model_observation: {
          ...observation,
          calls: [call, { ...call, reported_model: 'gpt-4.1-mini' }],
        },
      },
    ])
    assert.equal(result.summary, 'gpt-4.1-mini (last reply)')
    assert.equal(result.replies[0].answeringModel, 'gpt-4.1-mini')
    assert.deepEqual(result.replies[0].toolModels, ['gpt-4.1'])
  })

  it('does not credit a tool model when the final model is unreported or invalid', () => {
    for (const model_status of ['not_reported', 'invalid'] as const) {
      const result = summarizeConversationRouting('model-router', [
        {
          model_observation: {
            ...observation,
            calls: [call, { reported_model: null, model_status, usage: null }],
          },
        },
      ])
      assert.equal(result.summary, 'not reported (last reply)')
      assert.equal(result.replies[0].answeringModel, 'not reported')
      assert.deepEqual(result.replies[0].toolModels, ['gpt-4.1'])
    }
  })

  it('does not credit a router name or an earlier model for the final answer', () => {
    const result = summarizeConversationRouting('model-router', [
      {
        model_observation: {
          ...observation,
          calls: [call, { ...call, reported_model: 'model-router-triage' }],
        },
      },
    ])
    assert.equal(result.summary, 'not reported (last reply)')
    assert.equal(result.replies[0].answeringModel, 'not reported')
    assert.deepEqual(result.replies[0].toolModels, ['gpt-4.1'])
  })

  it('does not present a different deployment’s reply as a route', () => {
    const result = summarizeConversationRouting('model-router', [
      { model_observation: { deployment: 'gpt-4.1', calls: [call] } },
    ])
    assert.equal(result.summary, 'See reply models')
    assert.equal(result.replies[0].deployment, 'gpt-4.1')
    assert.equal(result.replies[0].answeringModel, 'gpt-4.1')
  })

  it('lists parallel specialist models without assigning roles to flattened calls', () => {
    const routing = {
      mode: 'auto',
      action: 'multi',
      target_agent_id: 'support',
      target_label: 'Support',
      target_agent_ids: ['support', 'billing'],
      fallback: false,
      triage_ms: 10,
    } as const
    const result = summarizeConversationRouting('model-router', [
      {
        routing: {
          ...routing,
          target_agent_ids: [...routing.target_agent_ids],
        },
        model_observation: {
          deployment: 'model-router',
          calls: [
            { ...call, model_status: 'reported' },
            { reported_model: null, model_status: 'not_reported', usage: null },
            {
              ...call,
              reported_model: 'gpt-4.1-mini',
              model_status: 'reported',
            },
          ],
        },
      },
    ])
    assert.deepEqual(result, {
      summary: 'Several models (last reply)',
      replies: [
        {
          kind: 'multi',
          deployment: 'model-router',
          models: ['gpt-4.1', 'gpt-4.1-mini'],
        },
      ],
    })
  })
})

describe('model observations', () => {
  it('keeps bounded, reported calls and nullable token counts', () => {
    assert.deepEqual(parseModelObservation(observation), observation)
    assert.deepEqual(
      parseModelObservation({
        ...observation,
        extra: 'ignored',
        calls: [{ ...call, extra: 'ignored' }],
      }),
      { deployment: 'model-router', calls: [call] },
    )
    assert.deepEqual(readModelObservation(observation), {
      observation,
      invalid: false,
    })
  })

  it('rejects malformed or inconsistent names, usage and call counts', () => {
    for (const bad of [
      null,
      { ...observation, deployment: 'invalid\nname' },
      { ...observation, deployment: 'model-router\n' },
      { ...observation, deployment: 'a'.repeat(129) },
      { ...observation, calls: [] },
      { ...observation, calls: Array(6).fill(call) },
      { ...observation, calls: [{ ...call, reported_model: null }] },
      { ...observation, calls: [{ ...call, reported_model: 'bad\nname' }] },
      { ...observation, calls: [{ ...call, reported_model: 'gpt-4.1\n' }] },
      { ...observation, calls: [{ ...call, model_status: 'not_reported' }] },
      { ...observation, calls: [{ ...call, model_status: 'unknown' }] },
      {
        ...observation,
        calls: [{ ...call, usage: { ...usage, input_tokens: -1 } }],
      },
      {
        ...observation,
        calls: [{ ...call, usage: { ...usage, output_tokens: true } }],
      },
      { ...observation, calls: [{ ...call, usage: { input_tokens: 100 } }] },
    ])
      assert.equal(parseModelObservation(bad), null)
  })

  it('rejects malformed observations and accepts missing or legacy replies', () => {
    assert.deepEqual(readModelObservation({ bad: true }), {
      observation: null,
      invalid: true,
    })
    for (const missing of [undefined, null])
      assert.deepEqual(readModelObservation(missing), {
        observation: null,
        invalid: false,
      })
  })

  it('formats inline routing badges truthfully from service-reported models', () => {
    const singleRouted = formatModelRoutingBadge({
      deployment: 'model-router',
      calls: [
        { reported_model: 'gpt-5-mini', model_status: 'reported', usage },
      ],
    })
    assert.equal(singleRouted.isRouted, true)
    assert.equal(singleRouted.text, 'model-router → gpt-5-mini')
    assert.match(singleRouted.title, /Requested deployment: model-router/)
    assert.match(singleRouted.title, /Service reported: gpt-5-mini/)

    const multiRouted = formatModelRoutingBadge({
      deployment: 'model-router',
      calls: [
        { reported_model: 'gpt-5-mini', model_status: 'reported', usage },
        { reported_model: 'gpt-5-mini', model_status: 'reported', usage },
        { reported_model: 'DeepSeek-V3', model_status: 'reported', usage },
        { reported_model: null, model_status: 'not_reported', usage: null },
      ],
    })
    assert.equal(multiRouted.isRouted, true)
    assert.equal(multiRouted.text, 'model-router → gpt-5-mini + 1 more')
    assert.deepEqual(multiRouted.distinctModels, ['gpt-5-mini', 'DeepSeek-V3'])
    assert.deepEqual(distinctReportedModels(null), [])

    const unreported = formatModelRoutingBadge({
      deployment: 'model-router',
      calls: [
        { reported_model: null, model_status: 'not_reported', usage: null },
        { reported_model: null, model_status: 'invalid', usage: null },
      ],
    })
    assert.equal(unreported.isRouted, false)
    assert.equal(unreported.text, 'model-router')
    assert.match(unreported.title, /Underlying model not reported/)

    const echoed = formatModelRoutingBadge({
      deployment: 'model-router',
      calls: [
        { reported_model: 'model-router', model_status: 'reported', usage },
      ],
    })
    assert.equal(echoed.isRouted, false)
    assert.equal(echoed.text, 'model-router')

    const fixedSame = formatModelRoutingBadge({
      deployment: 'gpt-5.4-mini',
      calls: [
        { reported_model: 'gpt-5.4-mini', model_status: 'reported', usage },
      ],
    })
    assert.equal(fixedSame.isRouted, false)
    assert.equal(fixedSame.text, 'gpt-5.4-mini')

    const versioned = formatModelRoutingBadge(
      {
        deployment: 'gpt-5-mini',
        calls: [
          {
            reported_model: 'gpt-5-mini-2026-04-01',
            model_status: 'reported',
            usage,
          },
        ],
      },
      { stored: true },
    )
    assert.equal(versioned.isRouted, true)
    assert.equal(versioned.text, 'gpt-5-mini → gpt-5-mini-2026-04-01')
    assert.match(versioned.title, /not reverified after reopening/)
  })
})
