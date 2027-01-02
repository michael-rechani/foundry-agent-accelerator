// Client-side round-trip importer for Foundry Agent Lab blueprints.
// Reads exported `.agent-bundle.zip` archives (via bounded central-directory
// parsing + native DecompressionStream) and `.foundry-agent.json` / raw
// AgentSpec JSON files so a person can remix an existing blueprint in Chat
// without uploading anything to a server first. Uses erasable TypeScript only
// so `node --test` can import it directly.

import {
  MAX_SPEC_INSTRUCTIONS,
  validateSpec,
  type AgentSpec,
} from './agent-spec.ts'
import type { LibraryTemplate } from './library-catalog.ts'
import type { Agent } from './workspace-config.ts'

export type BlueprintFormat = 'bundle-zip' | 'foundry-json'

export type ImportedBlueprint = {
  spec: AgentSpec
  fromFile: boolean
  sourceFileName: string
  format: BlueprintFormat
  runtime?: string
  bundleKind?: string
  bundleFiles?: string[]
  importedAt: string
}

export const MAX_IMPORT_BYTES = 2 * 1024 * 1024
export const MAX_MANIFEST_BYTES = 128 * 1024
const MAX_ZIP_ENTRIES = 512
const MAX_TOOLS = 10
const MAX_SOURCE_FILE_NAME = 160
const EOCD_SIGNATURE = 0x06054b50
const CENTRAL_FILE_SIGNATURE = 0x02014b50
const LOCAL_FILE_SIGNATURE = 0x04034b50
const FORBIDDEN_KEYS = new Set(['__proto__', 'constructor', 'prototype'])
const DEFAULT_HUMAN_DECISION =
  'A person reviews the output before taking action.'

const decoder = new TextDecoder('utf-8', { fatal: false })

function own(record: Record<string, unknown>, key: string): unknown {
  return Object.prototype.hasOwnProperty.call(record, key)
    ? record[key]
    : undefined
}

function hasControlChar(value: string): boolean {
  for (let i = 0; i < value.length; i += 1) {
    const code = value.charCodeAt(i)
    if (code < 0x20 || code === 0x7f) return true
  }
  return false
}

function stripControlChars(value: string): string {
  let out = ''
  for (let i = 0; i < value.length; i += 1) {
    const code = value.charCodeAt(i)
    if (code >= 0x20 && code !== 0x7f) out += value[i]
  }
  return out
}

export const ACCEPTED_BLUEPRINT_EXTENSIONS = '.zip,.json'

export function isSupportedBlueprintFileName(fileName: string): boolean {
  const lower = fileName.trim().toLowerCase()
  return lower.endsWith('.zip') || lower.endsWith('.json')
}

function isZipMagic(bytes: Uint8Array): boolean {
  return (
    bytes.length >= 4 &&
    bytes[0] === 0x50 &&
    bytes[1] === 0x4b &&
    (bytes[2] === 0x03 || bytes[2] === 0x05) &&
    (bytes[3] === 0x04 || bytes[3] === 0x06)
  )
}

function trimmedText(value: unknown): string {
  return typeof value === 'string' ? value.trim() : ''
}

function cleanText(value: unknown, limit = MAX_SPEC_INSTRUCTIONS): string {
  const trimmed = trimmedText(value)
  return trimmed
    ? [...trimmed.slice(0, limit * 2)].slice(0, limit).join('')
    : ''
}

function sanitizeSourceFileName(fileName: string, fallback: string): string {
  const base = fileName.split(/[\\/]/).pop() ?? ''
  const cleaned = stripControlChars(base).replace(/["`]/g, '').trim()
  if (!cleaned || cleaned === '.' || cleaned === '..') {
    const safeFallback =
      stripControlChars(fallback)
        .replace(/[\\/"`]/g, '')
        .trim() || 'blueprint'
    const clipped = [...safeFallback.slice(0, (MAX_SOURCE_FILE_NAME - 5) * 2)]
      .slice(0, MAX_SOURCE_FILE_NAME - 5)
      .join('')
    return `${clipped}.json`
  }
  return [...cleaned.slice(0, MAX_SOURCE_FILE_NAME * 2)]
    .slice(0, MAX_SOURCE_FILE_NAME)
    .join('')
}

function stemNameFromFile(fileName: string): string {
  const base = fileName.split(/[\\/]/).pop() ?? ''
  const stripped = base
    .replace(/\.agent-bundle\.zip$/i, '')
    .replace(/\.foundry-agent\.json$/i, '')
    .replace(/\.(zip|json)$/i, '')
    .trim()
  if (!stripped) return 'Imported agent'
  if (/^[a-z0-9]+(?:[-_][a-z0-9]+)+$/i.test(stripped)) {
    return stripped
      .split(/[-_]+/)
      .filter(Boolean)
      .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
      .join(' ')
  }
  return stripped
}

async function inflateRawBounded(
  compressed: Uint8Array,
  maxBytes: number,
): Promise<Uint8Array> {
  if (typeof DecompressionStream !== 'function') {
    throw new Error(
      'This browser cannot decompress ZIP bundles. Import a .foundry-agent.json file instead.',
    )
  }
  const stream = new Blob([compressed as unknown as BlobPart])
    .stream()
    .pipeThrough(new DecompressionStream('deflate-raw'))
  const reader = stream.getReader()
  const chunks: Uint8Array[] = []
  let total = 0
  try {
    for (;;) {
      const { value, done } = await reader.read()
      if (done) break
      total += value.byteLength
      if (total > maxBytes) {
        await reader.cancel().catch(() => {})
        throw new Error('The bundle manifest is too large to import.')
      }
      chunks.push(value)
    }
  } catch (error) {
    await reader.cancel().catch(() => {})
    if (error instanceof Error && error.message.includes('too large')) {
      throw error
    }
    throw new Error('Could not decompress manifest.json from this ZIP bundle.')
  } finally {
    reader.releaseLock()
  }
  const out = new Uint8Array(total)
  let offset = 0
  for (const chunk of chunks) {
    out.set(chunk, offset)
    offset += chunk.byteLength
  }
  return out
}

type ZipPathResult =
  { kind: 'file'; path: string } | { kind: 'dir' } | { kind: 'unsafe' }

function classifyZipPath(rawName: string): ZipPathResult {
  if (!rawName || hasControlChar(rawName)) return { kind: 'unsafe' }
  const slashNormalized = rawName.replace(/\\/g, '/')
  if (slashNormalized.startsWith('/') || /^[a-zA-Z]:/.test(slashNormalized)) {
    return { kind: 'unsafe' }
  }
  const isDir = slashNormalized.endsWith('/')
  const rawSegments = (
    isDir ? slashNormalized.slice(0, -1) : slashNormalized
  ).split('/')
  const safeSegments: string[] = []
  for (const segment of rawSegments) {
    if (segment === '..') return { kind: 'unsafe' }
    if (segment === '' || segment === '.') continue
    safeSegments.push(segment)
  }
  if (safeSegments.length === 0) {
    return isDir || slashNormalized === '.'
      ? { kind: 'dir' }
      : { kind: 'unsafe' }
  }
  if (isDir) return { kind: 'dir' }
  return { kind: 'file', path: safeSegments.join('/') }
}

function sanitizeManifestFileKeys(
  files: Record<string, unknown>,
): string[] | undefined {
  const safe: string[] = []
  for (const key of Object.keys(files)) {
    if (safe.length >= MAX_ZIP_ENTRIES) break
    if (FORBIDDEN_KEYS.has(key)) continue
    const classified = classifyZipPath(key)
    if (classified.kind !== 'file') continue
    if (
      FORBIDDEN_KEYS.has(classified.path) ||
      classified.path.split('/').some((seg) => FORBIDDEN_KEYS.has(seg))
    ) {
      continue
    }
    safe.push(classified.path)
  }
  return safe.length > 0 ? safe : undefined
}

export async function readZipManifest(
  bytes: Uint8Array,
): Promise<{ manifestText: string; entryNames: string[] }> {
  if (bytes.byteLength > MAX_IMPORT_BYTES) {
    throw new Error('Files over 2 MB cannot be imported here.')
  }
  if (bytes.byteLength < 22) {
    throw new Error('This file is not a valid ZIP archive.')
  }
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength)
  const minOffset = Math.max(0, bytes.byteLength - 65535 - 22)
  let eocdOffset = -1
  for (let offset = bytes.byteLength - 22; offset >= minOffset; offset -= 1) {
    if (view.getUint32(offset, true) === EOCD_SIGNATURE) {
      const commentLen = view.getUint16(offset + 20, true)
      if (offset + 22 + commentLen === bytes.byteLength) {
        eocdOffset = offset
        break
      }
    }
  }
  if (eocdOffset < 0) {
    throw new Error('This file is not a valid ZIP archive.')
  }
  const diskNumber = view.getUint16(eocdOffset + 4, true)
  const cdStartDisk = view.getUint16(eocdOffset + 6, true)
  const diskEntries = view.getUint16(eocdOffset + 8, true)
  const entryCount = view.getUint16(eocdOffset + 10, true)
  const cdSize = view.getUint32(eocdOffset + 12, true)
  const cdOffset = view.getUint32(eocdOffset + 16, true)
  if (diskNumber !== 0 || cdStartDisk !== 0 || diskEntries !== entryCount) {
    throw new Error('Multi-disk ZIP archives cannot be imported.')
  }
  if (
    entryCount === 0xffff ||
    cdSize === 0xffffffff ||
    cdOffset === 0xffffffff
  ) {
    throw new Error('ZIP64 archives cannot be imported.')
  }
  if (entryCount > MAX_ZIP_ENTRIES) {
    throw new Error('This ZIP archive has too many entries to inspect safely.')
  }
  if (cdOffset + cdSize > eocdOffset) {
    throw new Error('This ZIP archive has an invalid directory header.')
  }

  type ZipEntry = {
    name: string
    flags: number
    method: number
    compressedSize: number
    uncompressedSize: number
    localHeaderOffset: number
  }
  const entries: ZipEntry[] = []
  let cursor = cdOffset
  for (let i = 0; i < entryCount; i += 1) {
    if (cursor + 46 > cdOffset + cdSize) {
      throw new Error('This ZIP archive directory is truncated.')
    }
    if (view.getUint32(cursor, true) !== CENTRAL_FILE_SIGNATURE) {
      throw new Error('This ZIP archive directory is corrupted.')
    }
    const flags = view.getUint16(cursor + 8, true)
    const method = view.getUint16(cursor + 10, true)
    const compressedSize = view.getUint32(cursor + 20, true)
    const uncompressedSize = view.getUint32(cursor + 24, true)
    const nameLen = view.getUint16(cursor + 28, true)
    const extraLen = view.getUint16(cursor + 30, true)
    const commentLen = view.getUint16(cursor + 32, true)
    const localHeaderOffset = view.getUint32(cursor + 42, true)
    const nextCursor = cursor + 46 + nameLen + extraLen + commentLen
    if (nextCursor > cdOffset + cdSize) {
      throw new Error('This ZIP archive entry header is truncated.')
    }
    const rawName = decoder.decode(
      bytes.subarray(cursor + 46, cursor + 46 + nameLen),
    )
    const classified = classifyZipPath(rawName)
    if (classified.kind === 'unsafe') {
      throw new Error('This ZIP archive contains an unsafe file path.')
    }
    if (classified.kind === 'file') {
      entries.push({
        name: classified.path,
        flags,
        method,
        compressedSize,
        uncompressedSize,
        localHeaderOffset,
      })
    }
    cursor = nextCursor
  }

  const rootManifest = entries.find((entry) => entry.name === 'manifest.json')
  const nestedManifests = entries.filter(
    (entry) =>
      entry.name.endsWith('/manifest.json') &&
      entry.name.split('/').length === 2,
  )
  const manifest =
    rootManifest ??
    (nestedManifests.length === 1 ? nestedManifests[0] : undefined)
  if (!manifest) {
    throw new Error(
      'No manifest.json found in this ZIP. Import an exported .agent-bundle.zip or .foundry-agent.json file.',
    )
  }
  if ((manifest.flags & 0x1) !== 0) {
    throw new Error('Encrypted ZIP bundles cannot be imported.')
  }
  if (manifest.uncompressedSize > MAX_MANIFEST_BYTES) {
    throw new Error('The bundle manifest is too large to import.')
  }
  if (manifest.localHeaderOffset + 30 > cdOffset) {
    throw new Error('The manifest entry header is out of bounds.')
  }
  if (
    view.getUint32(manifest.localHeaderOffset, true) !== LOCAL_FILE_SIGNATURE
  ) {
    throw new Error('The manifest entry header is corrupted.')
  }
  const localFlags = view.getUint16(manifest.localHeaderOffset + 6, true)
  const localMethod = view.getUint16(manifest.localHeaderOffset + 8, true)
  if ((localFlags & 0x1) !== 0) {
    throw new Error('Encrypted ZIP bundles cannot be imported.')
  }
  if (localMethod !== manifest.method) {
    throw new Error(
      'The manifest entry header does not match the archive directory.',
    )
  }
  const localNameLen = view.getUint16(manifest.localHeaderOffset + 26, true)
  const localExtraLen = view.getUint16(manifest.localHeaderOffset + 28, true)
  const dataStart =
    manifest.localHeaderOffset + 30 + localNameLen + localExtraLen
  const dataEnd = dataStart + manifest.compressedSize
  if (dataEnd > cdOffset || dataEnd > bytes.byteLength) {
    throw new Error('The manifest data in this ZIP is truncated.')
  }
  const compressed = bytes.subarray(dataStart, dataEnd)

  let plain: Uint8Array
  if (manifest.method === 0) {
    if (manifest.compressedSize !== manifest.uncompressedSize) {
      throw new Error('The manifest entry sizes do not match.')
    }
    if (manifest.compressedSize > MAX_MANIFEST_BYTES) {
      throw new Error('The bundle manifest is too large to import.')
    }
    plain = compressed
  } else if (manifest.method === 8) {
    plain = await inflateRawBounded(compressed, MAX_MANIFEST_BYTES)
  } else {
    throw new Error(
      `Unsupported ZIP compression method (${manifest.method}) in manifest.json.`,
    )
  }
  return {
    manifestText: decoder.decode(plain),
    entryNames: entries.map((entry) => entry.name),
  }
}

function parseToolsList(value: unknown): string[] {
  const result: string[] = []
  if (Array.isArray(value)) {
    for (const item of value) {
      if (result.length >= MAX_TOOLS) break
      let label = ''
      if (typeof item === 'string') {
        label = cleanText(item, 80)
      } else if (item && typeof item === 'object' && !Array.isArray(item)) {
        const obj = item as Record<string, unknown>
        label = cleanText(
          own(obj, 'name') ?? own(obj, 'type') ?? own(obj, 'id'),
          80,
        )
      }
      if (label) result.push(label)
    }
    return result
  }
  if (typeof value === 'string') {
    for (const part of value.split(',')) {
      if (result.length >= MAX_TOOLS) break
      const label = cleanText(part, 80)
      if (label) result.push(label)
    }
    return result
  }
  return result
}

function normalizeBlueprintJson(
  raw: unknown,
  fileName: string,
  format: BlueprintFormat,
  entryNames?: string[],
): ImportedBlueprint {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) {
    throw new Error('The imported file must contain a JSON object.')
  }
  const data = raw as Record<string, unknown>
  const rawDefinition = own(data, 'definition')
  const definition =
    rawDefinition &&
    typeof rawDefinition === 'object' &&
    !Array.isArray(rawDefinition)
      ? (rawDefinition as Record<string, unknown>)
      : null
  const rawMetadata = own(data, 'metadata')
  const metadata =
    rawMetadata &&
    typeof rawMetadata === 'object' &&
    !Array.isArray(rawMetadata)
      ? (rawMetadata as Record<string, unknown>)
      : null

  const fallbackName = stemNameFromFile(fileName)
  const name =
    cleanText(own(data, 'name'), 80) ||
    (metadata ? cleanText(own(metadata, 'name'), 80) : '') ||
    fallbackName
  const instructions =
    (definition && trimmedText(own(definition, 'instructions'))) ||
    trimmedText(own(data, 'instructions'))
  if (!instructions) {
    throw new Error(
      'This file does not include agent instructions. Export a .agent-bundle.zip or .foundry-agent.json from the Lab first.',
    )
  }
  // Check the selected source before validateSpec clips model-generated drafts.
  if (
    instructions.length > MAX_SPEC_INSTRUCTIONS * 2 ||
    [...instructions].length > MAX_SPEC_INSTRUCTIONS
  ) {
    throw new Error(
      `Shorten the instructions to ${MAX_SPEC_INSTRUCTIONS.toLocaleString('en-US')} characters or fewer and import the file again. Nothing was imported.`,
    )
  }
  const summary =
    cleanText(own(data, 'summary'), 500) ||
    cleanText(own(data, 'description'), 500) ||
    `Imported blueprint for ${name}.`
  const inputs =
    cleanText(own(data, 'inputs'), 500) ||
    (metadata ? cleanText(own(metadata, 'inputs'), 500) : '')
  const outputs =
    cleanText(own(data, 'outputs'), 500) ||
    (metadata ? cleanText(own(metadata, 'outputs'), 500) : '')
  const humanDecision =
    cleanText(own(data, 'human_decision'), 500) ||
    (metadata ? cleanText(own(metadata, 'who_decides'), 500) : '') ||
    (metadata ? cleanText(own(metadata, 'human_decision'), 500) : '') ||
    DEFAULT_HUMAN_DECISION
  const tools = parseToolsList(
    own(data, 'tools_needed') ??
      (metadata ? own(metadata, 'tools_to_connect') : undefined) ??
      (definition ? own(definition, 'tools') : undefined),
  )
  const closestTemplate =
    cleanText(own(data, 'closest_template'), 80) ||
    (metadata ? cleanText(own(metadata, 'closest_library_agent'), 80) : '') ||
    null

  const spec = validateSpec({
    name,
    summary,
    instructions,
    inputs,
    outputs,
    tools_needed: tools,
    human_decision: humanDecision,
    closest_template: closestTemplate,
  })
  if (!spec) {
    throw new Error('The imported blueprint is missing required fields.')
  }

  const rawFiles = own(data, 'files')
  const manifestFiles =
    rawFiles && typeof rawFiles === 'object' && !Array.isArray(rawFiles)
      ? sanitizeManifestFileKeys(rawFiles as Record<string, unknown>)
      : undefined
  return {
    spec,
    fromFile: true,
    sourceFileName: sanitizeSourceFileName(fileName, spec.name),
    format,
    runtime: cleanText(own(data, 'runtime'), 60) || undefined,
    bundleKind: cleanText(own(data, 'kind'), 40) || undefined,
    bundleFiles:
      entryNames && entryNames.length > 0 ? entryNames : manifestFiles,
    importedAt: new Date().toISOString(),
  }
}

export async function parseBlueprintBytes(
  fileName: string,
  bytes: Uint8Array,
): Promise<ImportedBlueprint> {
  if (!bytes.byteLength) {
    throw new Error('The selected file is empty.')
  }
  if (bytes.byteLength > MAX_IMPORT_BYTES) {
    throw new Error('Files over 2 MB cannot be imported here.')
  }
  const wantsZip =
    fileName.trim().toLowerCase().endsWith('.zip') || isZipMagic(bytes)
  if (wantsZip) {
    const { manifestText, entryNames } = await readZipManifest(bytes)
    let parsed: unknown
    try {
      parsed = JSON.parse(manifestText)
    } catch {
      throw new Error('manifest.json inside this ZIP is not valid JSON.')
    }
    return normalizeBlueprintJson(parsed, fileName, 'bundle-zip', entryNames)
  }

  let parsed: unknown
  try {
    parsed = JSON.parse(decoder.decode(bytes))
  } catch {
    throw new Error(
      'Could not read this file as JSON. Import a .agent-bundle.zip or .foundry-agent.json file.',
    )
  }
  return normalizeBlueprintJson(parsed, fileName, 'foundry-json')
}

export async function parseBlueprintFile(
  file: File,
): Promise<ImportedBlueprint> {
  if (file.size > MAX_IMPORT_BYTES) {
    throw new Error('Files over 2 MB cannot be imported here.')
  }
  const buffer = await file.arrayBuffer()
  return parseBlueprintBytes(file.name, new Uint8Array(buffer))
}

export function blueprintFromFlagshipAgent(
  agent: Agent,
  template?: LibraryTemplate,
): ImportedBlueprint {
  const name =
    cleanText(agent.label, 80) ||
    cleanText(template?.label, 80) ||
    'Custom agent'
  const summary =
    cleanText(template?.summary, 500) ||
    cleanText(agent.description, 500) ||
    `Customized version of ${name}.`

  const fallbackInstructions = [
    cleanText(agent.description, 500),
    agent.guidance?.delegation
      ? `How to work: ${cleanText(agent.guidance.delegation, 800)}`
      : '',
    agent.guidance?.output
      ? `Output format: ${cleanText(agent.guidance.output, 500)}`
      : '',
    agent.guidance?.limits
      ? `Boundaries and human review: ${cleanText(agent.guidance.limits, 500)}`
      : '',
  ]
    .filter(Boolean)
    .join('\n\n')

  const instructions =
    cleanText(template?.instructions) ||
    fallbackInstructions ||
    `Assist users with ${name} requests clearly and accurately.`

  const inputs =
    cleanText(template?.input, 500) ||
    cleanText(agent.guidance?.input, 500) ||
    (agent.prompts[0]?.label
      ? `Requests like "${cleanText(agent.prompts[0].label, 120)}"`
      : '')

  const outputs =
    cleanText(template?.output, 500) || cleanText(agent.guidance?.output, 500)

  const seenTools = new Set<string>()
  const tools: string[] = []
  for (const rawTool of [
    ...(template?.tools.map((tool) => tool.name) ?? []),
    ...Object.keys(agent.tools),
  ]) {
    if (tools.length >= MAX_TOOLS) break
    const cleaned = cleanText(rawTool, 80)
    if (cleaned && !seenTools.has(cleaned)) {
      seenTools.add(cleaned)
      tools.push(cleaned)
    }
  }

  const humanDecision =
    cleanText(template?.human_decision, 500) ||
    cleanText(template?.limits, 500) ||
    cleanText(agent.guidance?.limits, 500) ||
    DEFAULT_HUMAN_DECISION

  const closestTemplate = cleanText(template?.id ?? agent.id, 80) || null

  const spec = validateSpec({
    name,
    summary,
    instructions,
    inputs,
    outputs,
    tools_needed: tools,
    human_decision: humanDecision,
    closest_template: closestTemplate,
  })!

  const runtime =
    agent.agent_kind === 'hosted'
      ? 'hosted-agent'
      : agent.agent_kind === 'prompt'
        ? 'prompt-agent'
        : template?.model_profile?.label
          ? cleanText(template.model_profile.label, 60) || undefined
          : undefined

  return {
    spec,
    fromFile: false,
    sourceFileName: sanitizeSourceFileName(
      `${agent.id}.foundry-agent.json`,
      spec.name,
    ),
    format: 'foundry-json',
    runtime,
    bundleKind: 'flagship',
    importedAt: new Date().toISOString(),
  }
}

// Grounds the Agent designer on an imported blueprint without cluttering the
// visible conversation transcript. Sent as the leading user/assistant exchange
// so the model sees every current field and emits a fresh updated agent-spec.
export function remixHistoryPrefix(
  blueprint: ImportedBlueprint,
): { role: 'user' | 'assistant'; content: string }[] {
  const safeSpecJson = JSON.stringify(blueprint.spec, null, 2).replace(
    /```/g,
    '\\u0060\\u0060\\u0060',
  )
  return [
    {
      role: 'user',
      content: `I imported an existing agent blueprint from "${blueprint.sourceFileName}" so we can remix and refine it.`,
    },
    {
      role: 'assistant',
      content: `Loaded ${blueprint.spec.name}. Tell me what you want to adjust and I will return an updated agent-spec.\n\n\`\`\`agent-spec\n${safeSpecJson}\n\`\`\``,
    },
  ]
}
