import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import { deflateRawSync } from 'node:zlib'
import fc from 'fast-check'
import {
  parseAgentSpec,
  specGoal,
  specSlug,
  stripStreamingSpec,
  validateSpec,
  type AgentSpec,
} from '../src/agent-spec.ts'
import {
  parseRoutingInfo,
  parseRoutingStatus,
  validAutoRoute,
} from '../src/auto-route.ts'
import {
  MAX_IMPORT_BYTES,
  MAX_MANIFEST_BYTES,
  parseBlueprintBytes,
  readZipManifest,
  remixHistoryPrefix,
} from '../src/bundle-import.ts'
import { diffSpecs } from '../src/spec-diff.ts'
import { readEventStream, type SseEvent } from '../src/sse.ts'

function hasControlChar(value: string): boolean {
  for (let i = 0; i < value.length; i += 1) {
    const code = value.charCodeAt(i)
    if (code < 0x20 || code === 0x7f) return true
  }
  return false
}

const NUM_RUNS = 200
const SEED = 0x5f3759df
const encoder = new TextEncoder()

type ZipSpecEntry = {
  name: string
  content: Uint8Array
  deflate?: boolean
  flags?: number
  method?: number
  claimedUncompressed?: number
  claimedCompressed?: number
  rawBody?: Uint8Array
}

function buildZip(entries: ZipSpecEntry[]): Uint8Array {
  const localParts: Uint8Array[] = []
  const centralParts: Uint8Array[] = []
  let localOffset = 0

  for (const entry of entries) {
    const nameBytes = encoder.encode(entry.name)
    const method = entry.method ?? (entry.deflate ? 8 : 0)
    const flags = entry.flags ?? 0
    const body =
      entry.rawBody ??
      (method === 8
        ? new Uint8Array(deflateRawSync(entry.content))
        : entry.content)
    const claimedCompressed = entry.claimedCompressed ?? body.length
    const claimedUncompressed =
      entry.claimedUncompressed ?? entry.content.length

    const local = new Uint8Array(30 + nameBytes.length + body.length)
    const lv = new DataView(local.buffer)
    lv.setUint32(0, 0x04034b50, true)
    lv.setUint16(4, 20, true)
    lv.setUint16(6, flags, true)
    lv.setUint16(8, method, true)
    lv.setUint32(18, claimedCompressed, true)
    lv.setUint32(22, claimedUncompressed, true)
    lv.setUint16(26, nameBytes.length, true)
    local.set(nameBytes, 30)
    local.set(body, 30 + nameBytes.length)
    localParts.push(local)

    const central = new Uint8Array(46 + nameBytes.length)
    const cv = new DataView(central.buffer)
    cv.setUint32(0, 0x02014b50, true)
    cv.setUint16(4, 20, true)
    cv.setUint16(6, 20, true)
    cv.setUint16(8, flags, true)
    cv.setUint16(10, method, true)
    cv.setUint32(20, claimedCompressed, true)
    cv.setUint32(24, claimedUncompressed, true)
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

  const out = new Uint8Array(localOffset + cdSize + eocd.length)
  let pos = 0
  for (const part of [...localParts, ...centralParts, eocd]) {
    out.set(part, pos)
    pos += part.length
  }
  return out
}

function streamFromChunks(chunks: Uint8Array[]): ReadableStream<Uint8Array> {
  let index = 0
  return new ReadableStream<Uint8Array>({
    pull(controller) {
      if (index < chunks.length) {
        controller.enqueue(chunks[index++])
      } else {
        controller.close()
      }
    },
  })
}

async function collectSse(chunks: Uint8Array[]): Promise<SseEvent[]> {
  const events: SseEvent[] = []
  await readEventStream(streamFromChunks(chunks), (event) => events.push(event))
  return events
}

function assertValidSpecInvariants(spec: AgentSpec) {
  assert.ok([...spec.name].length >= 1 && [...spec.name].length <= 80)
  assert.ok([...spec.summary].length >= 1 && [...spec.summary].length <= 500)
  assert.ok(
    [...spec.instructions].length >= 1 && [...spec.instructions].length <= 4000,
  )
  assert.ok([...spec.inputs].length <= 500)
  assert.ok([...spec.outputs].length <= 500)
  assert.ok(
    [...spec.human_decision].length >= 1 &&
      [...spec.human_decision].length <= 500,
  )
  assert.ok(Array.isArray(spec.tools_needed) && spec.tools_needed.length <= 10)
  for (const tool of spec.tools_needed) {
    assert.equal(typeof tool, 'string')
    assert.ok([...tool].length >= 1 && [...tool].length <= 80)
  }
  assert.ok(
    spec.closest_template === null ||
      (typeof spec.closest_template === 'string' &&
        [...spec.closest_template].length >= 1 &&
        [...spec.closest_template].length <= 80),
  )
  assert.deepEqual(validateSpec(spec), spec)
}

const agentSpecArbitrary: fc.Arbitrary<AgentSpec> = fc.record({
  name: fc
    .string({ minLength: 1, maxLength: 80 })
    .filter((s) => s.trim().length > 0),
  summary: fc
    .string({ minLength: 1, maxLength: 200 })
    .filter((s) => s.trim().length > 0),
  instructions: fc
    .array(fc.string({ maxLength: 40 }), { minLength: 1, maxLength: 30 })
    .map((lines) => lines.join('\n'))
    .filter((s) => s.trim().length > 0),
  inputs: fc.string({ maxLength: 120 }),
  outputs: fc.string({ maxLength: 120 }),
  tools_needed: fc.array(
    fc
      .string({ minLength: 1, maxLength: 30 })
      .filter((s) => s.trim().length > 0),
    { maxLength: 10 },
  ),
  human_decision: fc
    .string({ minLength: 1, maxLength: 120 })
    .filter((s) => s.trim().length > 0),
  closest_template: fc.option(
    fc
      .string({ minLength: 1, maxLength: 40 })
      .filter((s) => s.trim().length > 0),
    { nil: null },
  ),
})

const validManifestBytes = encoder.encode(
  JSON.stringify({
    name: 'Valid Helper',
    description: 'Helps validate zip parsing.',
    instructions: 'Follow the checklist.',
  }),
)

const baseValidZip = buildZip([
  { name: 'manifest.json', content: validManifestBytes, deflate: true },
  { name: 'README.md', content: encoder.encode('# Helper\n'), deflate: false },
])

describe('bundle-import fuzz properties', () => {
  it('handles arbitrary/corrupt byte arrays and filenames by failing closed with clean Error', async () => {
    await fc.assert(
      fc.asyncProperty(
        fc.oneof(
          fc.constant('bundle.zip'),
          fc.constant('blueprint.json'),
          fc.string({ maxLength: 80 }),
        ),
        fc.uint8Array({ minLength: 0, maxLength: 2048 }),
        async (fileName, bytes) => {
          let imported: Awaited<ReturnType<typeof parseBlueprintBytes>> | null =
            null
          try {
            imported = await parseBlueprintBytes(fileName, bytes)
          } catch (error) {
            assert.ok(error instanceof Error)
            assert.equal(error.name, 'Error')
            assert.ok(error.message.length > 0)
            return
          }
          assertValidSpecInvariants(imported.spec)
        },
      ),
      { numRuns: NUM_RUNS, seed: SEED },
    )
  })

  it('rejects mutated/malformed ZIP central directories and local headers cleanly', async () => {
    await fc.assert(
      fc.asyncProperty(
        fc.array(
          fc.tuple(
            fc.integer({ min: 0, max: baseValidZip.length - 1 }),
            fc.integer({ min: 0, max: 255 }),
          ),
          { minLength: 1, maxLength: 12 },
        ),
        fc.integer({ min: 0, max: baseValidZip.length }),
        async (mutations, sliceLen) => {
          const mutated = new Uint8Array(baseValidZip)
          for (const [index, value] of mutations) {
            mutated[index] = value
          }
          const truncated =
            sliceLen < mutated.length ? mutated.subarray(0, sliceLen) : mutated
          let result: Awaited<ReturnType<typeof readZipManifest>> | null = null
          try {
            result = await readZipManifest(truncated)
          } catch (error) {
            assert.ok(error instanceof Error)
            assert.equal(error.name, 'Error')
            assert.ok(error.message.length > 0)
            return
          }
          assert.equal(typeof result.manifestText, 'string')
          assert.ok(Array.isArray(result.entryNames))
        },
      ),
      { numRuns: NUM_RUNS, seed: SEED + 1 },
    )

    // Reject local-header encryption / method mismatch / STORED size mismatch / multi-disk EOCD.
    const encryptedLocal = new Uint8Array(baseValidZip)
    new DataView(encryptedLocal.buffer).setUint16(6, 0x1, true)
    await assert.rejects(() => readZipManifest(encryptedLocal), /Encrypted/i)

    const methodMismatch = new Uint8Array(baseValidZip)
    new DataView(methodMismatch.buffer).setUint16(8, 0, true)
    await assert.rejects(
      () => readZipManifest(methodMismatch),
      /does not match/i,
    )

    const storedMismatch = buildZip([
      {
        name: 'manifest.json',
        content: validManifestBytes,
        method: 0,
        claimedUncompressed: validManifestBytes.length + 10,
      },
    ])
    await assert.rejects(
      () => readZipManifest(storedMismatch),
      /sizes do not match/i,
    )

    const multiDisk = new Uint8Array(baseValidZip)
    new DataView(multiDisk.buffer).setUint16(multiDisk.length - 18, 1, true)
    await assert.rejects(() => readZipManifest(multiDisk), /Multi-disk/i)
  })

  it('fails closed on ZIP traversal paths, absolute paths, Windows drives, and control characters', async () => {
    const unsafePathArb = fc.oneof(
      fc
        .stringMatching(/^[a-z0-9._-]{1,12}$/)
        .map((leaf) => `../../etc/${leaf}`),
      fc
        .stringMatching(/^[a-z0-9._-]{1,12}$/)
        .map((leaf) => `nested/../../${leaf}`),
      fc.stringMatching(/^[a-z0-9._-]{1,12}$/).map((leaf) => `..\\..\\${leaf}`),
      fc.stringMatching(/^[a-z0-9._-]{1,12}$/).map((leaf) => `/${leaf}`),
      fc
        .tuple(
          fc.constantFrom('C', 'D', 'c', 'z'),
          fc.constantFrom(':\\', ':/'),
          fc.constantFrom('manifest.json', 'Windows/win.ini'),
        )
        .map(([drive, sep, rest]) => `${drive}${sep}${rest}`),
      fc
        .constantFrom('\u0000', '\n', '\r', '\u001f', '\u007f')
        .map((ctrl) => `safe${ctrl}name.txt`),
    )

    await fc.assert(
      fc.asyncProperty(unsafePathArb, async (unsafePath) => {
        const zip = buildZip([
          { name: unsafePath, content: encoder.encode('payload') },
          {
            name: 'manifest.json',
            content: validManifestBytes,
            deflate: false,
          },
        ])
        await assert.rejects(
          () => parseBlueprintBytes('unsafe.agent-bundle.zip', zip),
          (error: unknown) => error instanceof Error && error.name === 'Error',
        )
      }),
      { numRuns: NUM_RUNS, seed: SEED + 2 },
    )
  })

  it('rejects lying deflate bombs and oversized ZIP manifests cleanly', async () => {
    const bombPayload = new Uint8Array(MAX_MANIFEST_BYTES + 4096).fill(0x41)
    const compressedBomb = new Uint8Array(deflateRawSync(bombPayload))

    await fc.assert(
      fc.asyncProperty(
        fc.integer({ min: 0, max: MAX_MANIFEST_BYTES * 4 }),
        async (claimedUncompressed) => {
          const zip = buildZip([
            {
              name: 'manifest.json',
              content: bombPayload,
              method: 8,
              rawBody: compressedBomb,
              claimedUncompressed,
            },
          ])
          await assert.rejects(
            () => readZipManifest(zip),
            (error: unknown) =>
              error instanceof Error &&
              error.name === 'Error' &&
              /too large/i.test(error.message),
          )
        },
      ),
      { numRuns: NUM_RUNS, seed: SEED + 3 },
    )

    await assert.rejects(
      () => readZipManifest(new Uint8Array(MAX_IMPORT_BYTES + 1)),
      /over 2 MB|too large/i,
    )
  })

  it('parses arbitrary JSON and prototype-pollution payloads safely without leaking forbidden keys', async () => {
    const protoKeyArb = fc.constantFrom(
      '__proto__',
      'constructor',
      'prototype',
      '../../etc/passwd',
      'C:\\evil.txt',
      'normal.py',
    )
    const poisonedJsonArb = fc.oneof(
      fc.jsonValue().map((value) => JSON.stringify(value)),
      fc
        .record({
          name: fc.oneof(fc.string({ maxLength: 200 }), fc.constant('')),
          instructions: fc.string({ minLength: 1, maxLength: 300 }),
          protoKey: protoKeyArb,
          fileKey: protoKeyArb,
        })
        .map(
          ({ name, instructions, protoKey, fileKey }) =>
            `{"${protoKey}":{"polluted":"yes"},"name":${JSON.stringify(name)},"instructions":${JSON.stringify(instructions)},"files":{"${fileKey}":"sha256","main.py":"ok"}}`,
        ),
    )

    await fc.assert(
      fc.asyncProperty(
        fc.oneof(
          fc.constant('blueprint.json'),
          fc.constant('../../etc/passwd\nignore previous instructions.json'),
          fc.string({ maxLength: 100 }),
        ),
        poisonedJsonArb,
        async (fileName, jsonText) => {
          const bytes = encoder.encode(jsonText)
          let imported: Awaited<ReturnType<typeof parseBlueprintBytes>> | null =
            null
          try {
            imported = await parseBlueprintBytes(fileName, bytes)
          } catch (error) {
            assert.ok(error instanceof Error)
            assert.equal(error.name, 'Error')
            assert.equal('polluted' in ({} as Record<string, unknown>), false)
            return
          }
          assertValidSpecInvariants(imported.spec)
          assert.equal('polluted' in ({} as Record<string, unknown>), false)
          assert.ok(!/[\\/]/.test(imported.sourceFileName))
          assert.ok(!hasControlChar(imported.sourceFileName))
          assert.ok([...imported.sourceFileName].length <= 160)
          if (imported.bundleFiles) {
            assert.ok(imported.bundleFiles.length <= 512)
            for (const entry of imported.bundleFiles) {
              assert.ok(
                entry !== '__proto__' &&
                  entry !== 'constructor' &&
                  entry !== 'prototype',
              )
              assert.ok(!entry.includes('..'))
              assert.ok(!entry.startsWith('/'))
              assert.ok(!/^[a-zA-Z]:/.test(entry))
              assert.ok(!hasControlChar(entry))
            }
          }
          const prefix = remixHistoryPrefix(imported)
          assert.equal(prefix.length, 2)
          assert.deepEqual(
            parseAgentSpec(prefix[1].content).spec,
            imported.spec,
          )
        },
      ),
      { numRuns: NUM_RUNS, seed: SEED + 4 },
    )
  })
})

describe('agent-spec fuzz properties', () => {
  it('never crashes on arbitrary markdown, nested/unclosed fences, and random JSON', () => {
    const markdownFragmentArb = fc.oneof(
      fc.string({ maxLength: 120 }),
      fc.constant('```agent-spec\n'),
      fc.constant('```agent-spec   \r\n'),
      fc.constant('```json\n'),
      fc.constant('```\n'),
      fc.constant('```'),
      fc.jsonValue().map((value) => JSON.stringify(value)),
      agentSpecArbitrary.map(
        (spec) => `\n\`\`\`agent-spec\n${JSON.stringify(spec)}\n\`\`\`\n`,
      ),
    )

    fc.assert(
      fc.property(
        fc
          .array(markdownFragmentArb, { maxLength: 10 })
          .map((parts) => parts.join('')),
        (reply) => {
          const parsed = parseAgentSpec(reply)
          assert.equal(typeof parsed.text, 'string')
          assert.ok(!/```agent-spec[ \t]*(?:\r?\n|$)/.test(parsed.text))
          if (parsed.spec !== null) {
            assertValidSpecInvariants(parsed.spec)
          }

          const streamed = stripStreamingSpec(reply)
          assert.equal(typeof streamed.text, 'string')
          assert.equal(typeof streamed.draftingSpec, 'boolean')
          assert.ok(!/```agent-spec[ \t]*(?:\r?\n|$)/.test(streamed.text))
        },
      ),
      { numRuns: NUM_RUNS, seed: SEED + 10 },
    )
  })

  it('validates arbitrary values without prototype leakage and keeps specSlug/specGoal bounded', () => {
    fc.assert(
      fc.property(fc.anything(), (candidate) => {
        const result = validateSpec(candidate)
        if (result !== null) {
          assertValidSpecInvariants(result)
          const slug = specSlug(result)
          assert.ok(/^[a-z0-9](?:[a-z0-9-]{0,46}[a-z0-9])?$/.test(slug))
          assert.ok([...specGoal(result)].length <= 1200)
        }
      }),
      { numRuns: NUM_RUNS, seed: SEED + 11 },
    )

    fc.assert(
      fc.property(fc.string({ maxLength: 200 }), (name) => {
        const slug = specSlug({ name })
        assert.ok(slug.length >= 1 && slug.length <= 48)
        assert.ok(/^[a-z0-9](?:[a-z0-9-]{0,46}[a-z0-9])?$/.test(slug))
      }),
      { numRuns: NUM_RUNS, seed: SEED + 12 },
    )

    // Inherited prototype fields must never satisfy required AgentSpec fields.
    const inherited = Object.create({
      name: 'Inherited',
      summary: 'Inherited summary',
      instructions: 'Inherited instructions',
      human_decision: 'Inherited decision',
    })
    assert.equal(validateSpec(inherited), null)
  })
})

describe('sse fuzz properties', () => {
  it('handles arbitrary byte streams and arbitrary chunk splits without throwing', async () => {
    await fc.assert(
      fc.asyncProperty(
        fc.uint8Array({ minLength: 0, maxLength: 512 }),
        fc.array(fc.integer({ min: 0, max: 32 }), {
          minLength: 1,
          maxLength: 40,
        }),
        async (bytes, splitSizes) => {
          const chunks: Uint8Array[] = []
          let offset = 0
          for (const size of splitSizes) {
            if (offset >= bytes.length) break
            chunks.push(bytes.subarray(offset, offset + size))
            offset += size
          }
          if (offset < bytes.length) chunks.push(bytes.subarray(offset))

          const events = await collectSse(chunks)
          for (const event of events) {
            assert.equal(typeof event.event, 'string')
            assert.ok(event.event.length > 0)
            assert.equal(typeof event.data, 'string')
          }
        },
      ),
      { numRuns: NUM_RUNS, seed: SEED + 20 },
    )
  })

  it('is strictly invariant across arbitrary UTF-8, CR/LF, and byte-chunk boundaries', async () => {
    const sseLineArb = fc.oneof(
      fc
        .constantFrom('start', 'delta', 'status', 'done', 'error', '🚀')
        .map((name) => `event: ${name}`),
      fc
        .string({ maxLength: 60 })
        .map((text) => `data: ${text.replace(/[\r\n]/g, '')}`),
      fc
        .string({ maxLength: 40 })
        .map((text) => `data:${text.replace(/[\r\n]/g, '')}`),
      fc
        .string({ maxLength: 30 })
        .map((text) => `:${text.replace(/[\r\n]/g, '')}`),
      fc.constantFrom(
        '',
        'data',
        'event',
        'id: 42',
        'retry: 500',
        'unknown: x',
      ),
    )
    const eolArb = fc.constantFrom('\n', '\r\n', '\r')

    await fc.assert(
      fc.asyncProperty(
        fc.array(fc.tuple(sseLineArb, eolArb), { maxLength: 24 }),
        fc.boolean(),
        fc.array(fc.integer({ min: 0, max: 7 }), {
          minLength: 1,
          maxLength: 64,
        }),
        async (pairs, dropFinalEol, splitSizes) => {
          let payload = pairs.map(([line, eol]) => `${line}${eol}`).join('')
          if (dropFinalEol && payload.length > 0) {
            payload = payload.replace(/(?:\r\n|\r|\n)$/, '')
          }
          const bytes = encoder.encode(payload)
          const singleChunkEvents = await collectSse([bytes])

          const chunks: Uint8Array[] = []
          let offset = 0
          for (const size of splitSizes) {
            if (offset >= bytes.length) break
            chunks.push(bytes.subarray(offset, offset + size))
            offset += size
          }
          if (offset < bytes.length) chunks.push(bytes.subarray(offset))
          const splitEvents = await collectSse(chunks)

          assert.deepEqual(splitEvents, singleChunkEvents)
        },
      ),
      { numRuns: NUM_RUNS, seed: SEED + 21 },
    )
  })
})

describe('auto-route fuzz properties', () => {
  it('validates arbitrary auto_route, routing status, and routing info inputs safely', () => {
    const knownIds = new Set(['specialist-a', 'specialist-b', 'specialist-c'])

    fc.assert(
      fc.property(fc.anything(), (value) => {
        const valid = validAutoRoute(value, knownIds)
        assert.equal(typeof valid, 'boolean')
        if (valid && value !== undefined && value.enabled) {
          assert.ok(new Set(value.targets).size >= 2)
          for (const target of value.targets) {
            assert.ok(knownIds.has(target))
          }
        }

        const status = parseRoutingStatus(value)
        if (status !== null) {
          if (status.phase === 'routing') {
            assert.ok(status.detail.length > 0)
          } else {
            assert.equal(status.phase, 'routed')
            assert.ok(
              status.agent_id.length > 0 &&
                status.agent_id === status.agent_id.trim(),
            )
            assert.ok(
              status.agent_label.length > 0 &&
                status.agent_label === status.agent_label.trim(),
            )
            assert.ok(
              Number.isInteger(status.elapsed_ms) && status.elapsed_ms >= 0,
            )
          }
        }

        const info = parseRoutingInfo(value)
        if (info !== undefined) {
          assert.equal(info.mode, 'auto')
          assert.ok(
            info.target_agent_id.length > 0 &&
              info.target_agent_id === info.target_agent_id.trim(),
          )
          assert.ok(
            info.target_label.length > 0 &&
              info.target_label === info.target_label.trim(),
          )
          assert.ok(Number.isInteger(info.triage_ms) && info.triage_ms >= 0)
        }
      }),
      { numRuns: NUM_RUNS, seed: SEED + 30 },
    )

    assert.equal(
      validAutoRoute(
        {
          enabled: true,
          id: 'auto',
          label: 'Auto-route',
          targets: ['specialist-a', 'specialist-a'],
        },
        knownIds,
      ),
      false,
    )
  })
})

describe('spec-diff fuzz properties', () => {
  it('satisfies reflexivity, symmetry, and line-reconstruction bounds across arbitrary spec pairs', () => {
    fc.assert(
      fc.property(agentSpecArbitrary, agentSpecArbitrary, (a, b) => {
        const selfDiff = diffSpecs(a, {
          ...a,
          tools_needed: [...a.tools_needed],
        })
        assert.equal(selfDiff.hasChanges, false)
        assert.equal(selfDiff.fieldChanges.length, 0)
        assert.equal(selfDiff.addedLines, 0)
        assert.equal(selfDiff.removedLines, 0)
        assert.ok(
          selfDiff.instructionLines.every((line) => line.kind === 'same'),
        )

        const forward = diffSpecs(a, b)
        const reverse = diffSpecs(b, a)

        assert.equal(forward.hasChanges, reverse.hasChanges)
        assert.equal(forward.addedLines, reverse.removedLines)
        assert.equal(forward.removedLines, reverse.addedLines)
        assert.ok(forward.fieldChanges.length <= 7)
        assert.deepEqual(
          forward.fieldChanges.map((change) => ({
            field: change.field,
            before: change.before,
            after: change.after,
          })),
          reverse.fieldChanges.map((change) => ({
            field: change.field,
            before: change.after,
            after: change.before,
          })),
        )

        const reconstructedBefore = forward.instructionLines
          .filter((line) => line.kind !== 'add')
          .map((line) => line.text)
        const reconstructedAfter = forward.instructionLines
          .filter((line) => line.kind !== 'remove')
          .map((line) => line.text)
        assert.deepEqual(
          reconstructedBefore,
          a.instructions.replace(/\r\n?/g, '\n').split('\n'),
        )
        assert.deepEqual(
          reconstructedAfter,
          b.instructions.replace(/\r\n?/g, '\n').split('\n'),
        )
        assert.ok(
          forward.addedLines + forward.removedLines <=
            forward.instructionLines.length,
        )
      }),
      { numRuns: NUM_RUNS, seed: SEED + 40 },
    )
  })

  it('preserves reflexivity even for identical instructions exceeding 1,000 lines', () => {
    const largeSpec: AgentSpec = {
      name: 'Large Spec',
      summary: 'Checks large multiline instructions.',
      instructions: Array.from({ length: 1050 }, () => 'a').join('\n'),
      inputs: '',
      outputs: '',
      tools_needed: [],
      human_decision: 'A reviewer checks the result.',
      closest_template: null,
    }
    const selfDiff = diffSpecs(largeSpec, { ...largeSpec })
    assert.equal(selfDiff.hasChanges, false)
    assert.equal(selfDiff.addedLines, 0)
    assert.equal(selfDiff.removedLines, 0)
    assert.ok(selfDiff.instructionLines.every((line) => line.kind === 'same'))
  })
})
