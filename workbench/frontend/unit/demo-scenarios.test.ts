import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { describe, it } from 'node:test'
import type { CreatedAgent } from '../src/agent-creation-client.ts'
import {
  agentForDemo,
  demoForSample,
  demoScenarios,
} from '../src/demo-scenarios.ts'
import { parseCatalog, previewAgents } from '../src/library-catalog.ts'
import type { Agent } from '../src/workspace-config.ts'

const catalog = parseCatalog(
  JSON.parse(
    await readFile(
      new URL('../tests/agent-templates.fixture.json', import.meta.url),
      'utf8',
    ),
  ),
)
const previews = previewAgents(catalog, 'lab-preview-agent')
const previewFor = (templateId: string) =>
  previews.find((item) => item.id === `library-${templateId}`)
const finance = demoScenarios.find((item) => item.id === 'finance-control')!
const support = demoScenarios.find((item) => item.id === 'support-escalation')!

function agent(id: string): Agent {
  return {
    id,
    label: id,
    category: 'Test',
    description: 'A test agent.',
    agent: id,
    tools: {},
    prompts: [],
  }
}

function created(
  templateId: string,
  status: CreatedAgent['status'],
  made: Agent | null,
): CreatedAgent {
  return {
    id: made?.id ?? 'created-none',
    name: 'Test copy',
    template_id: templateId,
    instructions: 'Test instructions.',
    runtime_name: 'lab-demo-test',
    version: '1',
    status,
    stage: status,
    created_at: '2027-04-12T10:00:00Z',
    updated_at: '2027-04-12T10:00:00Z',
    _etag: '"v1"',
    error: null,
    events: [],
    agent: made,
  }
}

describe('guided demo agent choice', () => {
  it('gives every demo an explicit problem, agent job and expected output', () => {
    for (const scenario of demoScenarios) {
      assert.ok(scenario.problem.trim(), scenario.id)
      assert.ok(scenario.agentDoes.trim(), scenario.id)
      assert.ok(scenario.expectedReturn.trim(), scenario.id)
    }
  })

  it('keeps all four flagship demo inputs identical to the catalog samples', () => {
    assert.equal(demoScenarios.length, 4)
    for (const demoId of [
      'support-escalation',
      'finance-control',
      'form-extraction',
      'purchasing-orders',
    ]) {
      const scenario = demoScenarios.find((item) => item.id === demoId)!
      const template = catalog.templates.find(
        (item) => item.id === scenario.templateId,
      )!
      assert.equal(scenario.input, template.sample_input, demoId)
      assert.equal(demoForSample(template.id, template.sample_input), scenario)
      assert.equal(
        demoForSample(
          template.id,
          `${template.sample_input}\nChanged request.`,
        ),
        undefined,
      )
      assert.equal(
        demoForSample('unrelated-template-id', template.sample_input),
        undefined,
      )
    }
  })

  it('has a library preview for every demo template', () => {
    for (const scenario of demoScenarios)
      assert.ok(previewFor(scenario.templateId), scenario.templateId)
  })

  it('uses a configured agent before anything else', () => {
    const configured = agent('customer-support-escalation')
    const copy = agent('created-1')
    assert.equal(
      agentForDemo(
        support,
        [configured, copy],
        [created(support.templateId, 'ready', copy)],
        previewFor,
      ),
      configured,
    )
  })

  it('uses a ready agent made from the template before the preview', () => {
    const copy = agent('created-1')
    assert.equal(
      agentForDemo(
        finance,
        [copy],
        [created(finance.templateId, 'ready', copy)],
        previewFor,
      ),
      copy,
    )
  })

  it('falls back to the library preview when nothing else can run', () => {
    const chosen = agentForDemo(finance, [], [], previewFor)
    assert.equal(chosen?.id, 'library-finance-contract-control')
  })

  it('does not use an agent made from the template that is not ready', () => {
    for (const status of ['creating', 'failed', 'interrupted'] as const) {
      const copy = agent('created-1')
      const chosen = agentForDemo(
        finance,
        [copy],
        [created(finance.templateId, status, copy)],
        previewFor,
      )
      assert.equal(chosen?.id, 'library-finance-contract-control', status)
    }
  })

  it('offers nothing when there is no preview for the template', () => {
    assert.equal(agentForDemo(finance, [], []), undefined)
    assert.equal(
      agentForDemo(finance, [], [], (templateId) =>
        templateId === finance.templateId ? undefined : previewFor(templateId),
      ),
      undefined,
    )
  })
})
