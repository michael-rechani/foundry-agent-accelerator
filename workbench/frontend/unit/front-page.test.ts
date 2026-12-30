import assert from 'node:assert/strict'
import test from 'node:test'
import { architectureTarget } from '../front/client/legacy-link.ts'
import { loadEvidence, modelName } from '../front/evidence.ts'
import { renderReplay, renderResult } from '../front/render.ts'

test('the front page numbers come from the recorded reports', () => {
  const evidence = loadEvidence()
  const { router, challenger } = evidence.lead
  assert.equal(router.costPer100.toFixed(2), '0.19')
  assert.equal(challenger.costPer100.toFixed(2), '3.23')
  assert.equal(router.medianSeconds.toFixed(1), '7.7')
  assert.equal(challenger.medianSeconds.toFixed(1), '21.2')
  assert.deepEqual(router.answeredBy, ['GPT-5.6 Luna'])
  assert.deepEqual(
    evidence.agents.map((agent) => agent.label),
    ['Customer support agent', 'Finance contract agent'],
  )
  const html = renderReplay(evidence) + renderResult(evidence)
  assert.match(html, /25 of 25/)
  assert.match(html, />3:37<[^]*>9:55</)
  assert.doesNotMatch(html, /purchas/i)
})

test('model names read as product names', () => {
  assert.equal(modelName('gpt-4.1-mini'), 'GPT-4.1 mini')
  assert.equal(modelName('gpt-5.6-luna'), 'GPT-5.6 Luna')
  assert.equal(modelName('gpt-5.1'), 'GPT-5.1')
})

test('old explorer links move to the architecture page', () => {
  assert.equal(
    architectureTarget('', '#architecture'),
    'architecture/#architecture',
  )
  assert.equal(
    architectureTarget('?ref=post', '#troubleshoot'),
    'architecture/?ref=post#troubleshoot',
  )
  assert.equal(architectureTarget('', ''), null)
  assert.equal(architectureTarget('?ref=github', '#how'), null)
  assert.equal(architectureTarget('', '#result-title'), null)
})
