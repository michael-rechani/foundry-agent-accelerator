import assert from 'node:assert/strict'
import { deflateRawSync } from 'node:zlib'
import { describe, it } from 'node:test'
import {
  specDefinition,
  specFileName,
  type AgentSpec,
} from '../src/agent-spec.ts'
import {
  blueprintFromFlagshipAgent,
  isSupportedBlueprintFileName,
  MAX_IMPORT_BYTES,
  MAX_MANIFEST_BYTES,
  parseBlueprintBytes,
  remixHistoryPrefix,
} from '../src/bundle-import.ts'

// Builds a minimal standard ZIP buffer (method 0 STORED or method 8 DEFLATED)
// matching Python zipfile output for unit testing without extra dependencies.
function buildZip(
  entries: { name: string; content: Uint8Array; deflate?: boolean }[],
): Uint8Array {
  const encoder = new TextEncoder()
  const localParts: Uint8Array[] = []
  const centralParts: Uint8Array[] = []
  let localOffset = 0

  for (const entry of entries) {
    const nameBytes = encoder.encode(entry.name)
    const method = entry.deflate ? 8 : 0
    const body = entry.deflate
      ? new Uint8Array(deflateRawSync(entry.content))
      : entry.content

    const local = new Uint8Array(30 + nameBytes.length + body.length)
    const lv = new DataView(local.buffer)
    lv.setUint32(0, 0x04034b50, true)
    lv.setUint16(4, 20, true)
    lv.setUint16(8, method, true)
    lv.setUint32(18, body.length, true)
    lv.setUint32(22, entry.content.length, true)
    lv.setUint16(26, nameBytes.length, true)
    local.set(nameBytes, 30)
    local.set(body, 30 + nameBytes.length)
    localParts.push(local)

    const central = new Uint8Array(46 + nameBytes.length)
    const cv = new DataView(central.buffer)
    cv.setUint32(0, 0x02014b50, true)
    cv.setUint16(4, 20, true)
    cv.setUint16(6, 20, true)
    cv.setUint16(10, method, true)
    cv.setUint32(20, body.length, true)
    cv.setUint32(24, entry.content.length, true)
    cv.setUint16(28, nameBytes.length, true)
    cv.setUint32(42, localOffset, true)
    central.set(nameBytes, 46)
    centralParts.push(central)

    localOffset += local.length
  }

  const cdSize = centralParts.reduce((sum, part) => sum + part.length, 0)
  const eocd = new Uint8Array(22)
  const ev = new DataView(eocd.buffer)
  ev.setUint32(0, 0x06054b50, true)
  ev.setUint16(8, entries.length, true)
  ev.setUint16(10, entries.length, true)
  ev.setUint32(12, cdSize, true)
  ev.setUint32(16, localOffset, true)

  const total = localOffset + cdSize + eocd.length
  const out = new Uint8Array(total)
  let pos = 0
  for (const part of [...localParts, ...centralParts, eocd]) {
    out.set(part, pos)
    pos += part.length
  }
  return out
}

const sampleSpec: AgentSpec = {
  name: 'Renewal Checklist Helper',
  summary: 'Turns a renewal notice into a short checklist.',
  instructions:
    'List what the person must send before the renewal date.\nFlag missing signatures.',
  inputs: 'A renewal notice',
  outputs: 'A checklist',
  tools_needed: ['CRM', 'Document Search'],
  human_decision: 'A caseworker decides eligibility.',
  closest_template: 'document-intake',
}

describe('bundle-import', () => {
  it('round-trips a Foundry agent definition JSON exported by specDefinition', async () => {
    const exported = JSON.stringify(specDefinition(sampleSpec), null, 2)
    const bytes = new TextEncoder().encode(exported)
    const imported = await parseBlueprintBytes(specFileName(sampleSpec), bytes)

    assert.equal(imported.format, 'foundry-json')
    assert.equal(imported.spec.name, 'Renewal Checklist Helper')
    assert.equal(imported.spec.summary, sampleSpec.summary)
    assert.equal(imported.spec.instructions, sampleSpec.instructions)
    assert.equal(imported.spec.inputs, sampleSpec.inputs)
    assert.equal(imported.spec.outputs, sampleSpec.outputs)
    assert.deepEqual(imported.spec.tools_needed, ['CRM', 'Document Search'])
    assert.equal(imported.spec.human_decision, sampleSpec.human_decision)
    assert.equal(imported.spec.closest_template, 'document-intake')
  })

  it('parses a deflated .agent-bundle.zip archive with manifest.json', async () => {
    const manifest = {
      schema_version: 1,
      kind: 'prebuilt',
      name: 'hours-notice-helper',
      description: 'Explains a change in opening hours.',
      instructions: 'Explain the notice in plain words.',
      runtime: 'python3.12',
      smoke_test_prompt: 'What changed about Saturday hours?',
      files: { 'main.py': 'abc', 'instructions.md': 'def' },
    }
    const zip = buildZip([
      {
        name: 'manifest.json',
        content: new TextEncoder().encode(JSON.stringify(manifest)),
        deflate: true,
      },
      {
        name: 'agent.zip',
        content: new Uint8Array([0x50, 0x4b, 0x05, 0x06]),
        deflate: false,
      },
      {
        name: 'README.md',
        content: new TextEncoder().encode('# hours-notice-helper\n'),
        deflate: true,
      },
    ])

    const imported = await parseBlueprintBytes(
      'hours-notice-helper.agent-bundle.zip',
      zip,
    )
    assert.equal(imported.format, 'bundle-zip')
    assert.equal(imported.spec.name, 'hours-notice-helper')
    assert.equal(imported.spec.summary, 'Explains a change in opening hours.')
    assert.equal(
      imported.spec.instructions,
      'Explain the notice in plain words.',
    )
    assert.equal(imported.spec.inputs, '')
    assert.equal(imported.runtime, 'python3.12')
    assert.equal(imported.bundleKind, 'prebuilt')
    assert.deepEqual(imported.bundleFiles, [
      'manifest.json',
      'agent.zip',
      'README.md',
    ])
  })

  it('parses stored (uncompressed) ZIP manifests as well', async () => {
    const manifest = {
      name: 'policy-intake',
      description: 'Routes incoming policy drafts.',
      instructions: 'Ask for the missing policy number.',
    }
    const zip = buildZip([
      {
        name: 'manifest.json',
        content: new TextEncoder().encode(JSON.stringify(manifest)),
        deflate: false,
      },
    ])
    const imported = await parseBlueprintBytes('policy-intake.zip', zip)
    assert.equal(imported.spec.name, 'policy-intake')
    assert.equal(
      imported.spec.instructions,
      'Ask for the missing policy number.',
    )
  })

  it('rejects ZIP files missing manifest.json or missing instructions', async () => {
    const noManifest = buildZip([
      { name: 'README.md', content: new TextEncoder().encode('hi') },
    ])
    await assert.rejects(
      () => parseBlueprintBytes('empty.agent-bundle.zip', noManifest),
      /No manifest\.json found/,
    )

    const noInstructions = new TextEncoder().encode(
      JSON.stringify({ name: 'Incomplete', description: 'No prompt' }),
    )
    await assert.rejects(
      () => parseBlueprintBytes('bad.foundry-agent.json', noInstructions),
      /does not include agent instructions/,
    )
  })

  it('keeps all 4,000 Unicode characters from the selected instruction field', async () => {
    const instructions = '\u{1F4CB}'.repeat(3999) + '!'
    for (const data of [
      { instructions: 'long'.repeat(1200), definition: { instructions } },
      {
        instructions: `  ${instructions}\n`,
        definition: { instructions: ' ' },
      },
    ]) {
      const draft = await parseBlueprintBytes(
        'case.json',
        new TextEncoder().encode(JSON.stringify(data)),
      )
      assert.equal(draft.spec.instructions, instructions)
    }
  })

  it('rejects overlong JSON and ZIP instructions instead of dropping the end or switching fields', async () => {
    const instructions = 'x'.repeat(3999) + ' !'
    const content = new TextEncoder().encode(JSON.stringify({ instructions }))
    const nested = new TextEncoder().encode(
      JSON.stringify({
        instructions: 'Do not use the fallback.',
        definition: { instructions: '\u{1F4CB}'.repeat(4001) },
      }),
    )
    const message = /Shorten the instructions to 4,000 characters/
    await assert.rejects(parseBlueprintBytes('long.json', content), message)
    await assert.rejects(parseBlueprintBytes('nested.json', nested), message)
    const zip = buildZip([{ name: 'manifest.json', content, deflate: true }])
    await assert.rejects(parseBlueprintBytes('long.zip', zip), message)
  })

  it('enforces size bounds against oversized files and zip bombs', async () => {
    const tooLarge = new Uint8Array(MAX_IMPORT_BYTES + 1)
    await assert.rejects(
      () => parseBlueprintBytes('huge.json', tooLarge),
      /over 2 MB/,
    )

    const oversizedManifest = new Uint8Array(MAX_MANIFEST_BYTES + 2048).fill(
      0x20,
    )
    const bombZip = buildZip([
      { name: 'manifest.json', content: oversizedManifest, deflate: true },
    ])
    await assert.rejects(
      () => parseBlueprintBytes('bomb.agent-bundle.zip', bombZip),
      /too large/,
    )
  })

  it('builds a clean remix history prefix with an agent-spec block', async () => {
    const bytes = new TextEncoder().encode(JSON.stringify(sampleSpec))
    const imported = await parseBlueprintBytes('renewal.json', bytes)
    const prefix = remixHistoryPrefix(imported)
    assert.equal(prefix.length, 2)
    assert.equal(prefix[0].role, 'user')
    assert.equal(prefix[1].role, 'assistant')
    assert.match(prefix[1].content, /```agent-spec\n/)
    assert.match(prefix[1].content, /Renewal Checklist Helper/)
  })

  it('recognizes supported blueprint filenames', () => {
    assert.equal(isSupportedBlueprintFileName('demo.agent-bundle.zip'), true)
    assert.equal(isSupportedBlueprintFileName('demo.foundry-agent.JSON'), true)
    assert.equal(isSupportedBlueprintFileName('notes.txt'), false)
  })

  it('builds a valid remix blueprint from a flagship agent with or without a catalog template', () => {
    const flagship = {
      id: 'finance-contract-control',
      label: 'Finance & Contracts',
      category: 'Works in any sector',
      description: 'Checks invoices against contract rates.',
      agent: 'finance-contract-control-agent',
      agent_kind: 'hosted' as const,
      guidance: {
        input: 'Paste a fictional invoice.',
        output: 'Line-by-line totals and questions.',
        limits: 'Finance approvers release payments.',
        delegation: 'Compare invoice items to contract terms.',
        configuration: 'Uses read-only lookup tools.',
      },
      tools: {
        lookup_contract: 'Reads stored contract rates.',
        calculate_variance: 'Calculates line totals.',
      },
      prompts: [{ label: 'Check an invoice', text: 'Check invoice INV-100.' }],
    }

    const fromFallback = blueprintFromFlagshipAgent(flagship)
    assert.equal(fromFallback.format, 'foundry-json')
    assert.equal(
      fromFallback.sourceFileName,
      'finance-contract-control.foundry-agent.json',
    )
    assert.equal(fromFallback.runtime, 'hosted-agent')
    assert.equal(fromFallback.spec.name, 'Finance & Contracts')
    assert.equal(fromFallback.spec.summary, flagship.description)
    assert.match(fromFallback.spec.instructions, /Compare invoice items/)
    assert.deepEqual(fromFallback.spec.tools_needed, [
      'lookup_contract',
      'calculate_variance',
    ])
    assert.equal(
      fromFallback.spec.human_decision,
      'Finance approvers release payments.',
    )
    assert.equal(fromFallback.spec.closest_template, 'finance-contract-control')

    const enriched = blueprintFromFlagshipAgent(flagship, {
      id: 'finance-contract-control',
      category: 'Works in any sector',
      label: 'Finance & Contracts',
      summary: 'Checks invoices against contracts and flags discrepancies.',
      description: flagship.description,
      input: 'Paste an invoice and contract ID.',
      output: 'Variance table and approval routing.',
      limits: 'Read-only lookups only.',
      delegation: 'Check every line item.',
      example_request: 'Build a finance invoice reviewer.',
      instructions: 'Review every invoice line against the stored contract.',
      sample_input: 'Check INV-100.',
      expected_behavior: 'Flags overcharges.',
      human_decision: 'Finance lead approves payment.',
      tools: [
        {
          name: 'lookup_contract',
          description: 'Reads contract.',
          simulated: true,
        },
        {
          name: 'lookup_budget',
          description: 'Checks budget.',
          simulated: true,
        },
      ],
      model_profile: {
        id: 'tool_calling',
        label: 'Tool calling',
        reason: 'Calls tools.',
      },
      sector: { id: 'cross-sector', label: 'Works in any sector' },
      industry: { id: 'finance', label: 'Finance' },
      tasks: [{ id: 'review', label: 'Review' }],
      readiness: {
        id: 'ready',
        label: 'Ready',
        description: 'Ready to try.',
      },
      availability: {
        id: 'live',
        label: 'Live',
        description: 'Live in Lab.',
      },
      tool_mode: {
        id: 'simulated',
        label: 'Simulated',
        description: 'Uses simulated tools.',
      },
      prerequisites: [],
      runtime_hint: {
        relative_cost: 'medium',
        relative_latency: 'medium',
        basis: 'tool calls',
      },
      export: {
        exportable: true,
        availability: 'after_creation',
        package_format: 'zip',
        description: 'Exportable.',
      },
      keywords: [],
    })
    assert.equal(
      enriched.spec.summary,
      'Checks invoices against contracts and flags discrepancies.',
    )
    assert.equal(
      enriched.spec.instructions,
      'Review every invoice line against the stored contract.',
    )
    assert.equal(enriched.spec.human_decision, 'Finance lead approves payment.')
    assert.deepEqual(enriched.spec.tools_needed, [
      'lookup_contract',
      'lookup_budget',
      'calculate_variance',
    ])
  })
})
