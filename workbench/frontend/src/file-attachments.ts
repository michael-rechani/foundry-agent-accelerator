// Client-side and server-assisted document attachment helpers for chat.
// Plain-text formats extract directly in the browser (works offline and in
// local preview); .docx and .pdf delegate to POST /api/extract-document.

export const ACCEPTED_CHAT_FILE_EXTENSIONS = '.txt,.md,.csv,.json,.docx,.pdf'
export const MAX_ATTACHMENT_BYTES = 2 * 1024 * 1024
export const MAX_ATTACHMENT_CHARS = 24_000

const PLAIN_TEXT_MEDIA_TYPES: Record<string, string> = {
  '.txt': 'text/plain',
  '.md': 'text/markdown',
  '.csv': 'text/csv',
  '.json': 'application/json',
}

const SERVER_EXTRACTED_EXTENSIONS = new Set(['.docx', '.pdf'])
const DEFAULT_ATTACHMENT_PROMPT = 'Please review the attached document.'

export type AttachedDocument = {
  filename: string
  mediaType: string
  chars: number
  truncated: boolean
  text: string
}

export type ParsedPromptAttachment = {
  message: string
  attachment: {
    filename: string
    chars: number
    truncated: boolean
    text: string
  } | null
}

function fileExtension(filename: string): string {
  const leaf = filename.replace(/\\/g, '/').split('/').pop() ?? ''
  const dot = leaf.lastIndexOf('.')
  return dot > 0 ? leaf.slice(dot).toLowerCase() : ''
}

export function isBlueprintFilename(filename: string): boolean {
  const lower = filename.trim().toLowerCase()
  return (
    lower.endsWith('.agent-bundle.zip') ||
    lower.endsWith('.foundry-agent.json') ||
    lower.endsWith('.zip')
  )
}

export function isSupportedChatFile(filename: string): boolean {
  const ext = fileExtension(filename)
  return ext in PLAIN_TEXT_MEDIA_TYPES || SERVER_EXTRACTED_EXTENSIONS.has(ext)
}

function sanitizeDisplayFilename(filename: string): string {
  const leaf = (filename.replace(/\\/g, '/').split('/').pop() ?? '').trim()
  return leaf.replace(/[\r\n\t]+/g, ' ').slice(0, 160) || 'document.txt'
}

function stripControlChars(text: string): string {
  let out = ''
  for (let i = 0; i < text.length; i += 1) {
    const code = text.charCodeAt(i)
    if ((code >= 0x20 && code !== 0x7f) || code === 0x09 || code === 0x0a) {
      out += text[i]
    }
  }
  return out
}

function normalizeText(text: string): string {
  return stripControlChars(text.replace(/^\ufeff/, '').replace(/\r\n?/g, '\n'))
    .split('\n')
    .map((line) => line.replace(/[ \t]+$/g, ''))
    .join('\n')
    .trim()
    .replace(/\n{3,}/g, '\n\n')
}

function truncateText(
  text: string,
  maxChars = MAX_ATTACHMENT_CHARS,
): { text: string; truncated: boolean } {
  if (text.length <= maxChars) return { text, truncated: false }
  let sliced = text.slice(0, maxChars)
  const boundary = Math.max(sliced.lastIndexOf('\n'), sliced.lastIndexOf(' '))
  if (boundary >= maxChars - 200) sliced = sliced.slice(0, boundary)
  return { text: sliced.trimEnd(), truncated: true }
}

async function readFileBytes(file: File): Promise<Uint8Array> {
  if (typeof file.arrayBuffer === 'function') {
    return new Uint8Array(await file.arrayBuffer())
  }
  const text = await file.text()
  return new TextEncoder().encode(text)
}

export async function extractChatFile(
  file: File,
  options: {
    localPreview?: boolean
    fetchImpl?: typeof fetch
  } = {},
): Promise<AttachedDocument> {
  const filename = sanitizeDisplayFilename(file.name)
  const ext = fileExtension(filename)
  if (!isSupportedChatFile(filename)) {
    throw new Error(
      'Unsupported file type. Attach a .txt, .md, .csv, .json, .docx, or .pdf file.',
    )
  }
  if (file.size === 0) {
    throw new Error('The selected file is empty.')
  }
  if (file.size > MAX_ATTACHMENT_BYTES) {
    throw new Error('File exceeds the 2 MB upload limit.')
  }

  if (ext in PLAIN_TEXT_MEDIA_TYPES) {
    const bytes = await readFileBytes(file)
    if (bytes.includes(0)) {
      throw new Error(
        'This file appears to contain binary data rather than plain text.',
      )
    }
    const decoded = new TextDecoder('utf-8', { fatal: false }).decode(bytes)
    const normalized = normalizeText(decoded)
    if (!normalized) {
      throw new Error('No readable text was found in this file.')
    }
    const { text, truncated } = truncateText(normalized)
    return {
      filename,
      mediaType: PLAIN_TEXT_MEDIA_TYPES[ext],
      chars: text.length,
      truncated,
      text,
    }
  }

  if (options.localPreview) {
    throw new Error(
      `Extracting ${ext} files requires a connected Lab server. Attach a .txt, .md, .csv, or .json file, or paste the text directly.`,
    )
  }

  const form = new FormData()
  form.append('file', file, filename)
  const fetchFn = options.fetchImpl ?? fetch
  let response: Response
  try {
    response = await fetchFn('/api/extract-document', {
      method: 'POST',
      headers: { 'X-Workbench-Request': '1' },
      body: form,
    })
  } catch {
    throw new Error(
      `Could not reach the Lab server to extract ${filename}. Try a plain-text file or paste the text directly.`,
    )
  }

  let data: Record<string, unknown> | null = null
  try {
    const parsed: unknown = await response.json()
    if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
      data = parsed as Record<string, unknown>
    }
  } catch {
    data = null
  }

  if (!response.ok) {
    const serverMessage =
      data && typeof data.message === 'string' && data.message.trim()
        ? data.message.trim()
        : null
    if (serverMessage) throw new Error(serverMessage)
    if (response.status === 413) {
      throw new Error('File exceeds the 2 MB upload limit.')
    }
    if (response.status === 404) {
      throw new Error(
        `Document extraction is unavailable in this preview. Attach a .txt, .md, .csv, or .json file, or paste the text directly.`,
      )
    }
    throw new Error(`Could not extract text from ${filename}.`)
  }

  if (
    !data ||
    typeof data.text !== 'string' ||
    typeof data.filename !== 'string'
  ) {
    throw new Error(`Unexpected response while reading ${filename}.`)
  }

  return {
    filename: sanitizeDisplayFilename(data.filename),
    mediaType:
      typeof data.media_type === 'string'
        ? data.media_type
        : 'application/octet-stream',
    chars: typeof data.chars === 'number' ? data.chars : data.text.length,
    truncated: Boolean(data.truncated),
    text: data.text,
  }
}

export function formatCharCount(chars: number): string {
  return `${chars.toLocaleString('en-US')} ${chars === 1 ? 'char' : 'chars'}`
}

export function composePromptWithAttachment(
  draft: string,
  attachment: AttachedDocument | null,
): string {
  if (!attachment) return draft
  const trimmed = draft.trim()
  const lead = trimmed || DEFAULT_ATTACHMENT_PROMPT
  const safeName = sanitizeDisplayFilename(attachment.filename)
  const meta = `${formatCharCount(attachment.chars)}${attachment.truncated ? ', truncated' : ''}`
  return `${lead}\n\n--- Attached document: ${safeName} (${meta}) ---\n${attachment.text}\n--- End attached document ---`
}

const ATTACHED_BLOCK_RE =
  /(?:^|\n\n)--- Attached document: ([^\n]+?) \((\d[\d,]*) chars?(, truncated)?\) ---\n([\s\S]*?)\n--- End attached document ---\s*$/

export function splitAttachedPrompt(text: string): ParsedPromptAttachment {
  const match = ATTACHED_BLOCK_RE.exec(text)
  if (!match) return { message: text, attachment: null }
  const prefix = text.slice(0, match.index).trim()
  const filename = match[1].trim()
  const chars = Number.parseInt(match[2].replace(/,/g, ''), 10)
  const truncated = Boolean(match[3])
  const docText = match[4]
  return {
    message: prefix,
    attachment: {
      filename,
      chars: Number.isFinite(chars) ? chars : docText.length,
      truncated,
      text: docText,
    },
  }
}
