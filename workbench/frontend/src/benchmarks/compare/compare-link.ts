// Compare's view as a link, and back. A link carries run ids, test ids and view settings, never question or
// answer text. Everything read from one is checked: what can't be used is named, never guessed.
// Uses erasable TypeScript only so `node --test` can import it directly.
import { checkLabels } from '../../experiments.ts'
import { viewHashes } from '../../navigation.ts'
import { MAX_RUNS, MIN_RUNS } from './compare-model.ts'
import {
  changeKinds,
  columns,
  firstView,
  type CheckFilter,
  type ChangeKind,
  type Column,
  type CompareView,
  type SortKey,
} from './compare-tests.ts'

export type CompareLink =
  { ids: string[]; baseline: string; view: CompareView } | { problem: string }

// The open test of a link that can't be matched. Row keys are JSON, so this never names a real test.
export const missingTest = '?'
// The repeat of a link that can't be read. No attempt has it, so the test stays and the repeat is said to be missing.
export const missingRepeat = -1
const returnParam = 'compare'

const runId = /^[A-Za-z0-9](?:[A-Za-z0-9_-]|\.(?=[A-Za-z0-9])){0,79}$/
// No spaces, so a sentence such as a question can never travel as a test id.
const testId = /^[\p{L}\p{N}][\p{L}\p{N}_.:-]{0,119}$/u
// Categories are labels of up to 80 characters, as saved reports allow, without sentence punctuation.
const categoryId = /^[\p{L}\p{N}][\p{L}\p{N} _.&/()+:'’-]{0,79}$/u
const repeatNumber = /^[1-9]\d{0,3}$/

const views: CompareView['view'][] = ['summary', 'table', 'side']
const sorts: SortKey[] = [
  'test',
  'baseline-time',
  'compared-time',
  'baseline-cost',
  'compared-cost',
]
const known = [
  'runs',
  'base',
  'vs',
  'view',
  'change',
  'category',
  'check',
  'missed',
  'sort',
  'order',
  'case',
  'group',
  'repeat',
  'hide',
]

function testParts(key: string): [string, string] | null {
  try {
    const parts: unknown = JSON.parse(key)
    if (!Array.isArray(parts)) return null
    const [category, caseId] = parts as unknown[]
    return typeof category === 'string' &&
      typeof caseId === 'string' &&
      categoryId.test(category) &&
      testId.test(caseId)
      ? [category, caseId]
      : null
  } catch {
    return null
  }
}

// `view.compared` is the run on screen and `view.test` the test on screen.
// `leftOut` names what a link can't carry, so the person copying it can be told.
export function compareLink(
  ids: string[],
  baseline: string,
  view: CompareView,
): { hash: string; leftOut: string[] } {
  const params = new URLSearchParams({
    runs: ids.join(','),
    base: baseline,
    vs: view.compared,
  })
  const leftOut: string[] = []
  const { change, category, check, missedBy } = view.filters
  if (view.view !== 'summary') params.set('view', view.view)
  if (change) params.set('change', change)
  if (category !== null) {
    // An empty value tells whoever opens the link that a filter is missing from it.
    params.set('category', categoryId.test(category) ? category : '')
    if (!categoryId.test(category)) leftOut.push('the category filter')
  }
  if (check) params.set('check', check)
  if (missedBy) params.set('missed', missedBy)
  if (view.sort.by !== 'test') params.set('sort', view.sort.by)
  if (view.sort.descending) params.set('order', 'desc')
  if (view.view === 'side' && view.test) {
    const parts = testParts(view.test)
    if (parts) {
      params.set('group', parts[0])
      params.set('case', parts[1])
      if (view.repeat !== undefined)
        params.set('repeat', view.repeat === null ? 'none' : `${view.repeat}`)
    } else {
      // An empty case tells whoever opens the link that a test is missing from it.
      params.set('case', '')
      leftOut.push('the open test')
    }
  }
  if (view.hidden.length) params.set('hide', view.hidden.join(','))
  const query = params.toString().replaceAll('%2C', ',')
  return { hash: `${viewHashes.compare}?${query}`, leftOut }
}

export function comparisonShareUrl(
  page: URL,
  hash: string,
  entraSignIn: boolean,
) {
  const link = readCompareLink(hash)
  if (!entraSignIn || !link || 'problem' in link)
    return `${page.origin}${page.pathname}${hash}`
  // Easy Auth receives the query, not the fragment. Only send the comparison
  // settings to a fixed, same-origin return path. API requests still get 401.
  const landing = new URLSearchParams({
    [returnParam]: hash.slice(viewHashes.compare.length + 1),
  })
  const login = new URL('/.auth/login/aad', page.origin)
  login.searchParams.set('post_login_redirect_uri', `/?${landing}`)
  return login.href
}

export function comparisonReturnUrl(page: URL): URL | null {
  const values = page.searchParams.getAll(returnParam)
  if (!values.length) return null
  const target = new URL(page.href)
  target.searchParams.delete(returnParam)
  if (!target.hash) {
    // Let Compare show its existing invalid-link message rather than silently
    // dropping a malformed return or applying settings from another route.
    const query =
      values.length === 1 && values[0] && !values[0].includes('#')
        ? values[0]
        : 'runs='
    target.hash = `${viewHashes.compare}?${query}`
  }
  return target
}

// Null when the address is not a link to a comparison, such as plain #benchmarks/compare.
export function readCompareLink(hash: string): CompareLink | null {
  const at = hash.indexOf('?')
  if (at < 0 || hash.slice(0, at) !== viewHashes.compare) return null
  const params = new URLSearchParams(hash.slice(at + 1))
  const names = [...params.keys()]
  if (!names.length) return null

  const once = (name: string) => params.getAll(name).length === 1
  const ids = (params.get('runs') ?? '').split(',')
  const baseline = params.get('base') ?? ''
  if (
    !once('runs') ||
    !once('base') ||
    ids.length < MIN_RUNS ||
    ids.length > MAX_RUNS ||
    new Set(ids).size !== ids.length ||
    !ids.every((id) => runId.test(id)) ||
    !ids.includes(baseline)
  )
    return {
      problem:
        'This link doesn’t name a comparison the Lab can open. Pick the runs below.',
    }
  const compared = params.get('vs')
  if (
    compared !== null &&
    (!once('vs') || compared === baseline || !ids.includes(compared))
  )
    return {
      problem:
        'This link names a compared run that isn’t one of its runs, so nothing is shown from it. Pick the runs below.',
    }

  const ignored = new Set<string>()
  if (names.some((name) => !known.includes(name) || !once(name)))
    ignored.add('a setting the Lab doesn’t recognize')
  function read<T>(
    name: string,
    what: string,
    parse: (value: string) => T | null,
    otherwise: T,
  ): T {
    const value = params.get(name)
    if (value === null) return otherwise
    const found = parse(value)
    if (found !== null) return found
    ignored.add(what)
    return otherwise
  }
  const oneOf =
    <T extends string>(values: readonly T[]) =>
    (value: string) =>
      values.find((item) => item === value) ?? null

  const view = read('view', 'the view', oneOf(views), firstView.view)
  const hidden: Column[] = []
  for (const name of params.get('hide')?.split(',') ?? []) {
    const column = columns.find((item) => item === name)
    if (!column) ignored.add('a hidden column')
    else if (!hidden.includes(column)) hidden.push(column)
  }
  let by = read('sort', 'the sort order', oneOf(sorts), firstView.sort.by)
  let descending =
    read('order', 'the sort order', oneOf(['asc', 'desc'] as const), 'asc') ===
    'desc'
  if (hidden.includes(by as Column)) {
    ignored.add('the sort order')
    by = firstView.sort.by
    descending = false
  }

  let test = ''
  let repeat: number | null | undefined
  if (
    view === 'side' &&
    ['case', 'group', 'repeat'].some((n) => params.has(n))
  ) {
    const key = JSON.stringify([params.get('group'), params.get('case')])
    test = testParts(key) ? key : missingTest
    const wanted = params.get('repeat')
    if (wanted === 'none') repeat = null
    else if (wanted !== null)
      repeat = repeatNumber.test(wanted) ? Number(wanted) : missingRepeat
  }

  return {
    ids,
    baseline,
    view: {
      view,
      compared: compared ?? '',
      filters: {
        change: read<ChangeKind | null>(
          'change',
          'the change filter',
          oneOf(changeKinds),
          null,
        ),
        category: read<string | null>(
          'category',
          'the category filter',
          (value) => (categoryId.test(value) ? value : null),
          null,
        ),
        check: read<CheckFilter | null>(
          'check',
          'the failed check filter',
          oneOf([...(Object.keys(checkLabels) as CheckFilter[]), 'unnamed']),
          null,
        ),
        missedBy: read(
          'missed',
          'the missed by filter',
          oneOf(['baseline', 'compared'] as const),
          null,
        ),
      },
      sort: { by, descending },
      test,
      repeat,
      hidden,
      linked: [...ignored],
    },
  }
}
