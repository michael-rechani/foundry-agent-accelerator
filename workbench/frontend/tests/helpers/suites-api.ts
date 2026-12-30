import type { Page } from '@playwright/test'

export type MockSuite = {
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

export const savedSuite = (overrides: Partial<MockSuite> = {}): MockSuite => ({
  id: 'suite-0123456789ab',
  name: 'Support returns',
  version: 2,
  fingerprint: 'bdb34be3a1c2d4e5',
  caseCount: 6,
  expectedPointCount: 3,
  createdAt: '2026-12-20T09:00:00+00:00',
  expiresAt: '2027-01-19T09:00:00+00:00',
  versions: [2, 1],
  canChange: true,
  ...overrides,
})

const kase = (question: string, point = '', metadata = {}) => ({
  inputs: { question },
  outputs: { expected_point: point },
  metadata,
})

// What the preview answers for each file the specs import. Anything else is a file the Lab can't read.
export const previews: Record<string, unknown> = {
  'support-questions.csv': {
    format: 'csv',
    fingerprint: 'bdb34be3a1c2d4e5',
    caseCount: 6,
    cases: [
      kase('Can I return a lamp, a chair, or both?', 'receipt', {
        topic: 'returns',
      }),
      kase(
        'My lamp arrived broken. What can you do?',
        'Offers refund or replacement and asks for a photo',
      ),
      kase('What is the refund window?', '30 days'),
      kase('Wo ist meine Bestellung?'),
      kase('Can I change my order after it ships?'),
      kase('Do you price match?'),
    ],
    columns: ['question', 'expected_point', 'metadata.topic'],
    ignoredColumns: [],
  },
  'two-questions.jsonl': {
    format: 'jsonl',
    fingerprint: '77aa00bb11cc22dd',
    caseCount: 2,
    cases: [
      kase('Where is my order?', 'tracking'),
      kase('Do you ship abroad?'),
    ],
    columns: [],
    ignoredColumns: [],
  },
  'invisible-phrase.csv': {
    format: 'csv',
    fingerprint: 'ab235678a1c2d4e5',
    cases: [
      kase('What is the refund window?', '\uFEFF30 days'),
      kase('Is the order ready?', '\uFEFF'),
    ],
    columns: ['question', 'expected_point'],
    ignoredColumns: [],
  },
  'mapped.csv': {
    format: 'csv',
    fingerprint: '3f01e41c00000000',
    caseCount: 1,
    cases: [kase('What is the refund window?', '30 days')],
    columns: ['Prompt', 'Answer', 'Owner'],
    ignoredColumns: ['Owner'],
  },
}

const misaligned = {
  error: {
    code: 'invalid_suite',
    message: 'Line 3 has more fields than the header.',
    problems: [
      {
        line: 3,
        message:
          'Line 3 has more fields than the header. Put a field that contains a comma in double quotes, and give every row the same columns (leave expected_point empty if it has none).',
      },
      {
        line: 4,
        message:
          'Line 4 has fewer fields than the header. Put a field that contains a comma in double quotes, and give every row the same columns (leave expected_point empty if it has none).',
      },
    ],
    columns: ['question', 'expected_point'],
    needsMapping: false,
  },
}

const needsMapping = {
  error: {
    code: 'invalid_suite',
    message: 'Line 1 needs a question column.',
    problems: [
      {
        line: 1,
        message:
          'Line 1 needs a question column and, optionally, an expected_point column (words the answer must contain) and metadata.<name> columns. Map your columns to use other names.',
      },
    ],
    columns: ['Prompt', 'Answer', 'Owner'],
    needsMapping: true,
  },
}

type Body = {
  name?: string
  text?: string
  filename?: string
  columns?: Record<string, string>
}

// Answers every /api/benchmark-suites call from the page, so tests never leave the machine.
export async function mockSuites(
  page: Page,
  // `drafting` is the question-drafting status the listing carries; see draftStatus in drafts-api.ts.
  options: { enabled?: boolean; suites?: MockSuite[]; drafting?: unknown } = {},
) {
  const state = {
    listings: 0,
    suites: [...(options.suites ?? [])],
    previews: [] as Body[],
    saves: [] as Body[],
    deletes: [] as string[],
    exports: [] as string[],
    details: [] as string[],
  }
  await page.route('**/api/benchmark-suites**', async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname.replace('/api/benchmark-suites', '')
    const method = request.method()
    const json = (body: unknown, status = 200) =>
      route.fulfill({ json: body, status })
    if (path === '' && method === 'GET') {
      state.listings++
      return json({
        enabled: options.enabled ?? true,
        ttlDays: 30,
        suites: state.suites,
        limits: {
          maxCases: 50,
          maxCharacters: 1000,
          maxBytes: 786432,
          maxSuites: 50,
        },
        ...(options.drafting ? { drafting: options.drafting } : {}),
      })
    }
    if (path === '/preview' && method === 'POST') {
      const body = request.postDataJSON() as Body
      state.previews.push(body)
      const name = body.filename ?? ''
      if (name === 'mapped.csv' && !body.columns) return json(needsMapping, 400)
      return previews[name] ? json(previews[name]) : json(misaligned, 400)
    }
    if (path === '' && method === 'POST') {
      const body = request.postDataJSON() as Body
      state.saves.push(body)
      // A save without a file, such as approved drafted questions, is counted from its JSONL lines.
      const preview = (previews[body.filename ?? ''] as
        { fingerprint: string; caseCount: number } | undefined) ?? {
        fingerprint: 'd1a2f7e0c3b4a596',
        caseCount: (body.text ?? '').trim().split('\n').length,
      }
      const suite = savedSuite({
        id: 'suite-aaaaaaaaaaaa',
        name: body.name ?? '',
        version: 1,
        versions: [1],
        fingerprint: preview.fingerprint,
        caseCount: preview.caseCount,
      })
      state.suites.unshift(suite)
      return json({ suite, created: true }, 201)
    }
    if (path.endsWith('/export')) {
      state.exports.push(`${path}?${url.searchParams}`)
      const csv = url.searchParams.get('format') === 'csv'
      return route.fulfill({
        status: 200,
        body: csv
          ? 'question,expected_point\nWhat is the refund window?,30 days\n'
          : '{"inputs": {"question": "What is the refund window?"}, "outputs": {"expected_point": "30 days"}}\n',
        headers: {
          'Content-Type': csv ? 'text/csv' : 'application/x-ndjson',
          'Content-Disposition': `attachment; filename="support-returns-v2.${csv ? 'csv' : 'jsonl'}"`,
        },
      })
    }
    if (method === 'GET' && /^\/[^/]+$/.test(path)) {
      const found = state.suites.find((item) => item.id === path.slice(1))
      if (found) {
        state.details.push(`${path}?${url.searchParams}`)
        const preview = previews['support-questions.csv'] as {
          cases: unknown[]
        }
        return json({ ...found, cases: preview.cases })
      }
    }
    if (method === 'DELETE') {
      const id = path.slice(1)
      state.deletes.push(id)
      state.suites = state.suites.filter((item) => item.id !== id)
      return route.fulfill({ status: 204 })
    }
    return json({ error: { code: 'not_found', message: 'Not found.' } }, 404)
  })
  return state
}
