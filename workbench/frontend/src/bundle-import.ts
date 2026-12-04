// Client-side round-trip importer for Foundry Agent Lab blueprints.
// Reads exported `.agent-bundle.zip` archives (via bounded central-directory
// parsing + native DecompressionStream) and `.foundry-agent.json` / raw
// AgentSpec JSON files so a person can remix an existing blueprint in Chat
// without uploading anything to a server first. Uses erasable TypeScript only
// so `node --test` can import it directly.

import { validateSpec, type AgentSpec } from './agent-spec.ts'

export type BlueprintFormat = 'bundle-zip' | 'foundry-json'

export type ImportedBlueprint = {
  spec: AgentSpec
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
const EOCD_SIGNATURE = 0x06054b50
const CENTRAL_FILE_SIGNATURE = 0x02014b50
const LOCAL_FILE_SIGNATURE = 0x04034b50
const DEFAULT_HUMAN_DECISION =
  'A person reviews the output before taking action.'

const decoder = new TextDecoder('utf-8', { fatal: false })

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

function cleanText(value: unknown, limit = 4000): string {
  return typeof value === 'string'
    ? [...value.trim()].slice(0, limit).join('')
    : ''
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
        await reader.cancel()
        throw new Error('The bundle manifest is too large to import.')
      }
      chunks.push(value)
    }
  } catch (error) {
    if (error instanceof Error && error.message.includes('too large')) {
      throw error
    }
    throw new Error('Could not decompress manifest.json from this ZIP bundle.')
  }
  const out = new Uint8Array(total)
  let offset = 0
  for (const chunk of chunks) {
    out.set(chunk, offset)
    offset += chunk.byteLength
  }
  return out
}

function normalizeZipPath(rawName: string): string | null {
  const cleaned = rawName.replace(/\\/g, '/').replace(/^\.\//, '')
  if (!cleaned || cleaned.startsWith('/') || cleaned.includes('..')) {
    return null
  }
  return cleaned
}

export async function readZipManifest(
  bytes: Uint8Array,
): Promise<{ manifestText: string; entryNames: string[] }> {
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
  const entryCount = view.getUint16(eocdOffset + 10, true)
  const cdSize = view.getUint32(eocdOffset + 12, true)
  const cdOffset = view.getUint32(eocdOffset + 16, true)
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
    const normalized = normalizeZipPath(rawName)
    if (normalized && !normalized.endsWith('/')) {
      entries.push({
        name: normalized,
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
  if (manifest.localHeaderOffset + 30 > bytes.byteLength) {
    throw new Error('The manifest entry header is out of bounds.')
  }
  if (
    view.getUint32(manifest.localHeaderOffset, true) !== LOCAL_FILE_SIGNATURE
  ) {
    throw new Error('The manifest entry header is corrupted.')
  }
  const localNameLen = view.getUint16(manifest.localHeaderOffset + 26, true)
  const localExtraLen = view.getUint16(manifest.localHeaderOffset + 28, true)
  const dataStart =
    manifest.localHeaderOffset + 30 + localNameLen + localExtraLen
  const dataEnd = dataStart + manifest.compressedSize
  if (dataEnd > bytes.byteLength) {
    throw new Error('The manifest data in this ZIP is truncated.')
  }
  const compressed = bytes.subarray(dataStart, dataEnd)

  let plain: Uint8Array
  if (manifest.method === 0) {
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
  if (Array.isArray(value)) {
    return value
      .map((item) => {
        if (typeof item === 'string') return item.trim()
        if (item && typeof item === 'object') {
          const obj = item as Record<string, unknown>
          return cleanText(obj.name ?? obj.type ?? obj.id, 80)
        }
        return ''
      })
      .filter(Boolean)
  }
  if (typeof value === 'string') {
    return value
      .split(',')
      .map((item) => item.trim())
      .filter(Boolean)
  }
  return []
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
  const definition =
    data.definition &&
    typeof data.definition === 'object' &&
    !Array.isArray(data.definition)
      ? (data.definition as Record<string, unknown>)
      : null
  const metadata =
    data.metadata &&
    typeof data.metadata === 'object' &&
    !Array.isArray(data.metadata)
      ? (data.metadata as Record<string, unknown>)
      : null

  const fallbackName = stemNameFromFile(fileName)
  const name =
    cleanText(data.name, 80) || cleanText(metadata?.name, 80) || fallbackName
  const instructions =
    cleanText(definition?.instructions) || cleanText(data.instructions)
  if (!instructions) {
    throw new Error(
      'This file does not include agent instructions. Export a .agent-bundle.zip or .foundry-agent.json from the Lab first.',
    )
  }
  const summary =
    cleanText(data.summary, 500) ||
    cleanText(data.description, 500) ||
    `Imported blueprint for ${name}.`
  const inputs = cleanText(data.inputs, 500) || cleanText(metadata?.inputs, 500)
  const outputs =
    cleanText(data.outputs, 500) || cleanText(metadata?.outputs, 500)
  const humanDecision =
    cleanText(data.human_decision, 500) ||
    cleanText(metadata?.who_decides, 500) ||
    cleanText(metadata?.human_decision, 500) ||
    DEFAULT_HUMAN_DECISION
  const tools = parseToolsList(
    data.tools_needed ?? metadata?.tools_to_connect ?? definition?.tools,
  )
  const closestTemplate =
    cleanText(data.closest_template, 80) ||
    cleanText(metadata?.closest_library_agent, 80) ||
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

  const manifestFiles =
    data.files && typeof data.files === 'object' && !Array.isArray(data.files)
      ? Object.keys(data.files as Record<string, unknown>)
      : undefined
  return {
    spec,
    sourceFileName: fileName.trim() || `${spec.name}.json`,
    format,
    runtime: cleanText(data.runtime, 60) || undefined,
    bundleKind: cleanText(data.kind, 40) || undefined,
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

// Grounds the Agent designer on an imported blueprint without cluttering the
// visible conversation transcript. Sent as the leading user/assistant exchange
// so the model sees every current field and emits a fresh updated agent-spec.
export function remixHistoryPrefix(
  blueprint: ImportedBlueprint,
): { role: 'user' | 'assistant'; content: string }[] {
  return [
    {
      role: 'user',
      content: `I imported an existing agent blueprint from "${blueprint.sourceFileName}" so we can remix and refine it.`,
    },
    {
      role: 'assistant',
      content: `Loaded ${blueprint.spec.name}. Tell me what you want to adjust and I will return an updated agent-spec.\n\n\`\`\`agent-spec\n${JSON.stringify(blueprint.spec, null, 2)}\n\`\`\``,
    },
  ]
}
