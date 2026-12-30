import {
  FIREWALL_BLOCKED_MESSAGE,
  isFirewallBlock,
  readJson,
  requestJson,
} from '../request.ts'

// A saved suite version as the Lab lists it. Suites are shared in the Lab; `canChange` says whether the signed-in
// person (its creator) may add a version or delete it. The questions stay on the server until a
// person opens or exports it.
export type SuiteSummary = {
  id: string
  name: string
  version: number
  fingerprint: string
  caseCount: number
  expectedPointCount: number
  createdAt: string
  expiresAt: string
  versions: number[]
  canChange: boolean
}

export type SuiteCase = {
  inputs: { question: string }
  outputs: { expected_point: string }
  metadata: Record<string, string>
}

export type SuiteList = {
  enabled: boolean
  ttlDays: number
  maxCases: number
  maxBytes: number
  suites: SuiteSummary[]
}

export type SuitePreview = {
  format: SuiteFormat
  fingerprint: string
  cases: SuiteCase[]
  columns: string[]
  ignoredColumns: string[]
}

export type SuiteProblem = { line: number | null; message: string }

export type SuiteFormat = 'csv' | 'jsonl'

export type ColumnMap = { question: string; expected_point?: string }

// The saved suite a check will ask, by reference: the server reads its questions, so the run names this version.
export type SuiteChoice = Pick<
  SuiteSummary,
  'id' | 'name' | 'version' | 'fingerprint' | 'caseCount' | 'expectedPointCount'
>

export class SuiteError extends Error {
  readonly code: string
  readonly problems: SuiteProblem[]
  readonly columns: string[]
  readonly needsMapping: boolean

  constructor(
    message: string,
    code: string,
    problems: SuiteProblem[] = [],
    columns: string[] = [],
    needsMapping = false,
  ) {
    super(message)
    this.code = code
    this.problems = problems
    this.columns = columns
    this.needsMapping = needsMapping
  }
}

type Obj = Record<string, unknown>

const isObject = (value: unknown): value is Obj =>
  typeof value === 'object' && value !== null && !Array.isArray(value)

function unreadable(): never {
  throw new Error('Saved suites came back in a form this page cannot read.')
}

const text = (value: unknown) =>
  typeof value === 'string' ? value : unreadable()
const count = (value: unknown) =>
  typeof value === 'number' && Number.isInteger(value) && value >= 0
    ? value
    : unreadable()
const texts = (value: unknown) =>
  Array.isArray(value) ? value.map(text) : unreadable()

export function parseSuiteSummary(value: unknown): SuiteSummary {
  if (!isObject(value)) unreadable()
  return {
    id: text(value.id),
    name: text(value.name),
    version: count(value.version),
    fingerprint: text(value.fingerprint),
    caseCount: count(value.caseCount),
    expectedPointCount: count(value.expectedPointCount),
    createdAt: text(value.createdAt),
    expiresAt: text(value.expiresAt),
    versions: Array.isArray(value.versions)
      ? value.versions.map(count)
      : unreadable(),
    canChange: value.canChange === true,
  }
}

export function parseSuiteList(value: unknown): SuiteList {
  if (!isObject(value) || !isObject(value.limits)) unreadable()
  return {
    enabled: value.enabled === true,
    ttlDays: count(value.ttlDays),
    maxCases: count(value.limits.maxCases),
    maxBytes: count(value.limits.maxBytes),
    suites: Array.isArray(value.suites)
      ? value.suites.map(parseSuiteSummary)
      : unreadable(),
  }
}

function parseCase(value: unknown): SuiteCase {
  if (!isObject(value) || !isObject(value.inputs) || !isObject(value.outputs))
    unreadable()
  const metadata: Record<string, string> = {}
  if (isObject(value.metadata))
    for (const [key, item] of Object.entries(value.metadata))
      metadata[key] = text(item)
  return {
    inputs: { question: text(value.inputs.question) },
    outputs: { expected_point: text(value.outputs.expected_point ?? '') },
    metadata,
  }
}

export function parseSuitePreview(value: unknown): SuitePreview {
  if (!isObject(value) || !Array.isArray(value.cases)) unreadable()
  const format = value.format === 'csv' ? 'csv' : 'jsonl'
  return {
    format,
    fingerprint: text(value.fingerprint),
    cases: value.cases.map(parseCase),
    columns: texts(value.columns ?? []),
    ignoredColumns: texts(value.ignoredColumns ?? []),
  }
}

// A refused answer as a SuiteError: the server's plain words, and the problems by line when a file can't be read.
export function suiteErrorFrom(body: unknown, status: number): SuiteError {
  if (isFirewallBlock(body))
    return new SuiteError(FIREWALL_BLOCKED_MESSAGE, 'firewall_blocked')
  const error = isObject(body) && isObject(body.error) ? body.error : {}
  const code = typeof error.code === 'string' ? error.code : 'failed'
  const message =
    typeof error.message === 'string' && error.message
      ? error.message
      : status === 429
        ? 'Too many requests at once. Try again in a minute.'
        : 'The Lab could not do that. Try again.'
  const problems = Array.isArray(error.problems)
    ? error.problems.flatMap((item) =>
        isObject(item) && typeof item.message === 'string'
          ? [
              {
                line: typeof item.line === 'number' ? item.line : null,
                message: item.message,
              },
            ]
          : [],
      )
    : []
  const columns = Array.isArray(error.columns)
    ? error.columns.filter((item): item is string => typeof item === 'string')
    : []
  return new SuiteError(
    message,
    code,
    problems,
    columns,
    error.needsMapping === true,
  )
}

export const choiceOf = (suite: SuiteSummary): SuiteChoice => ({
  id: suite.id,
  name: suite.name,
  version: suite.version,
  fingerprint: suite.fingerprint,
  caseCount: suite.caseCount,
  expectedPointCount: suite.expectedPointCount,
})

export const shortFingerprint = (fingerprint: string) => fingerprint.slice(0, 8)

export function formatFor(filename: string, textValue: string): SuiteFormat {
  const name = filename.toLowerCase()
  if (name.endsWith('.csv')) return 'csv'
  if (/\.(jsonl|ndjson|json)$/.test(name)) return 'jsonl'
  return textValue
    .replace(/^\uFEFF/, '')
    .trimStart()
    .startsWith('{')
    ? 'jsonl'
    : 'csv'
}

// The questions a preview gives to the typed-question form: one line each, with its expected point.
export function typedQuestions(cases: SuiteCase[]) {
  return cases.map((item) => ({
    question: item.inputs.question,
    expectedPoint: item.outputs.expected_point,
  }))
}

// Whether imported questions fit the typed-question form: one line each, no more than `max`.
export function fitsTypedForm(cases: SuiteCase[], max: number) {
  return (
    cases.length <= max &&
    cases.every((item) => !/[\r\n]/.test(item.inputs.question))
  )
}

export function expiryWords(iso: string) {
  const date = new Date(iso)
  return Number.isNaN(date.getTime())
    ? ''
    : date.toLocaleDateString('en-US', {
        month: 'short',
        day: 'numeric',
        year: 'numeric',
      })
}

async function suitesRequest(
  path: string,
  options: RequestInit = {},
  signal?: AbortSignal,
): Promise<{ response: Response; data: unknown }> {
  const controller = new AbortController()
  const timer = window.setTimeout(() => controller.abort(), 30000)
  const cancel = () => controller.abort()
  signal?.addEventListener('abort', cancel, { once: true })
  try {
    const headers = new Headers(options.headers)
    headers.set('X-Workbench-Request', '1')
    if (options.body) headers.set('Content-Type', 'application/json')
    const result = await requestJson(
      `/api/benchmark-suites${path}`,
      { ...options, headers },
      controller.signal,
    )
    if (!result.response.ok)
      throw suiteErrorFrom(result.data, result.response.status)
    return result
  } finally {
    window.clearTimeout(timer)
    signal?.removeEventListener('abort', cancel)
  }
}

// One saved version with its cases, for showing a run's words to find next to its failed checks.
export async function getSuite(
  suite: Pick<SuiteSummary, 'id' | 'version'>,
  signal?: AbortSignal,
): Promise<{ fingerprint: string; cases: SuiteCase[] }> {
  const { data } = await suitesRequest(
    `/${encodeURIComponent(suite.id)}?version=${suite.version}`,
    {},
    signal,
  )
  if (!isObject(data) || !Array.isArray(data.cases)) unreadable()
  return {
    fingerprint: text(data.fingerprint),
    cases: data.cases.map(parseCase),
  }
}

export async function listSuites(signal?: AbortSignal): Promise<SuiteList> {
  return parseSuiteList((await suitesRequest('', {}, signal)).data)
}

// What a preview or save sends: the file's text, its format, and any column mapping.
export type PreviewRequest = {
  text: string
  format?: SuiteFormat
  filename?: string
  columns?: ColumnMap
}

const sourceBody = ({
  text: body,
  format,
  filename,
  columns,
}: PreviewRequest) => ({
  text: body,
  ...(format ? { format } : {}),
  ...(filename ? { filename } : {}),
  ...(columns ? { columns } : {}),
})

export async function previewSuite(
  source: PreviewRequest,
): Promise<SuitePreview> {
  const { data } = await suitesRequest('/preview', {
    method: 'POST',
    body: JSON.stringify(sourceBody(source)),
  })
  return parseSuitePreview(data)
}

export async function saveSuite(
  name: string,
  source: PreviewRequest,
): Promise<{ suite: SuiteSummary; created: boolean }> {
  const { data } = await suitesRequest('', {
    method: 'POST',
    body: JSON.stringify({ name, ...sourceBody(source) }),
  })
  if (!isObject(data)) unreadable()
  return {
    suite: parseSuiteSummary(data.suite),
    created: data.created === true,
  }
}

export async function deleteSuite(id: string): Promise<void> {
  const controller = new AbortController()
  const timer = window.setTimeout(() => controller.abort(), 30000)
  try {
    // A delete answers 204 with no body, so it is not read as JSON.
    const response = await fetch(
      `/api/benchmark-suites/${encodeURIComponent(id)}`,
      {
        method: 'DELETE',
        headers: { 'X-Workbench-Request': '1' },
        signal: controller.signal,
      },
    )
    if (!response.ok)
      throw suiteErrorFrom(await bodyOf(response), response.status)
  } finally {
    window.clearTimeout(timer)
  }
}

async function bodyOf(response: Response): Promise<unknown> {
  try {
    return await readJson(response)
  } catch {
    return {}
  }
}

// The export file for one saved version. Fetched with the Lab's request header, then handed to the browser.
export async function exportSuite(
  suite: Pick<SuiteSummary, 'id' | 'version'>,
  format: SuiteFormat,
): Promise<{ blob: Blob; filename: string }> {
  const controller = new AbortController()
  const timer = window.setTimeout(() => controller.abort(), 30000)
  try {
    const response = await fetch(
      `/api/benchmark-suites/${encodeURIComponent(suite.id)}/export?format=${format}&version=${suite.version}`,
      { headers: { 'X-Workbench-Request': '1' }, signal: controller.signal },
    )
    if (!response.ok)
      throw suiteErrorFrom(await bodyOf(response), response.status)
    const disposition = response.headers.get('Content-Disposition') ?? ''
    const filename =
      /filename="([^"]+)"/.exec(disposition)?.[1] ??
      `suite-v${suite.version}.${format}`
    return { blob: await response.blob(), filename }
  } finally {
    window.clearTimeout(timer)
  }
}
