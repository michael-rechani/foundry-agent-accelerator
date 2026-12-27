import assert from 'node:assert/strict'
import test from 'node:test'
import { loadTourData } from '../scripts/tour-data.mjs'
import { parseTrends } from '../src/evaluate-report/trends/trends-model.ts'
import { recordedResponse, type TourData } from '../src/tour/recorded-api.ts'

const data: TourData = loadTourData()
const chat = (agent: string, prompt: string) =>
  recordedResponse(data, '/api/tour/chat', {
    method: 'POST',
    body: JSON.stringify({ agent, prompt }),
  })

test('each library prompt returns only its own recorded answer', async () => {
  const libraryResponse = recordedResponse(data, '/api/tour/agents', {})
  const agents = await libraryResponse.json()
  assert.equal(agents.length, 4)
  assert.equal(new Set(agents.map(({ id }) => id)).size, 4)
  for (const agent of agents) {
    const entry = data.find(({ id }) => id === agent.id)
    assert.ok(entry)
    assert.equal('answer' in agent, false)
    const response = chat(agent.id, agent.prompt)
    assert.equal(response.status, 200)
    const reply = await response.json()
    assert.equal(reply.caseId, entry.answer.caseId)
    assert.equal(reply.text, entry.answer.text)
    assert.match(reply.label, /No model was called/)
    assert.equal(chat(agent.id, `${agent.prompt}?`).status, 400)
  }
  assert.equal(chat('unknown', data[0].prompt).status, 400)
  assert.equal(
    recordedResponse(data, '/api/tour/chat', { method: 'POST', body: '{' })
      .status,
    400,
  )
})

test('evaluation and trends expose the same saved results and reject live actions', async () => {
  const response = recordedResponse(data, '/api/evaluate/trends?days=180', {})
  const trends = parseTrends(await response.json())
  assert.equal(trends.points.length, 4)
  for (const point of trends.points) {
    const result = await recordedResponse(
      data,
      `/api/tour/evaluate/${point.agent}`,
      {},
    ).json()
    assert.equal(point.origin, 'reference')
    assert.equal(point.passRate, result.passed / result.cases)
    assert.equal(point.typicalReplyMs, result.medianSeconds * 1000)
    assert.equal(point.slowReplyMs, null)
  }
  assert.equal(
    recordedResponse(data, '/api/evaluate/runs', { method: 'POST' }).status,
    404,
  )
  assert.equal(
    recordedResponse(data, '/api/tour/evaluate/unknown', {}).status,
    404,
  )
  assert.throws(
    () =>
      recordedResponse(data, '/api/tour/agents', {
        signal: AbortSignal.abort(),
      }),
    { name: 'AbortError' },
  )
})
