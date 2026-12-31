import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  compareLink,
  comparisonReturnUrl,
  comparisonShareUrl,
  missingRepeat,
  missingTest,
  readCompareLink,
} from '../src/benchmarks/compare/compare-link.ts'
import {
  firstView,
  noFilters,
  type CompareView,
} from '../src/benchmarks/compare/compare-tests.ts'

const ids = ['run-a', 'run-b', 'run-c']
const full: CompareView = {
  view: 'side',
  compared: 'run-c',
  filters: {
    change: 'worse',
    category: 'your questions',
    check: 'unnamed',
    missedBy: 'compared',
  },
  sort: { by: 'compared-time', descending: true },
  test: JSON.stringify(['your questions', 'case-1']),
  repeat: 2,
  hidden: ['baseline-cost', 'compared-result'],
}

const opened = (hash: string) => {
  const link = readCompareLink(hash)
  assert.ok(link && 'view' in link, hash)
  return link
}
const problem = (hash: string) => {
  const link = readCompareLink(hash)
  assert.ok(link && 'problem' in link, hash)
  return link.problem
}

test('a link opens the runs and view it was copied from', () => {
  const { hash, leftOut } = compareLink(ids, 'run-a', full)
  assert.deepEqual(leftOut, [])
  assert.ok(hash.startsWith('#benchmarks/compare?runs=run-a,run-b,run-c&'))
  assert.deepEqual(opened(hash), {
    ids,
    baseline: 'run-a',
    view: { ...full, linked: [] },
  })
  const plain = compareLink(ids, 'run-b', { ...firstView, compared: 'run-a' })
  assert.equal(
    plain.hash,
    '#benchmarks/compare?runs=run-a,run-b,run-c&base=run-b&vs=run-a',
  )
  const unnumbered = compareLink(ids, 'run-a', { ...full, repeat: null })
  assert.equal(opened(unnumbered.hash).view.repeat, null)
})

test('only an address with link settings is read', () => {
  for (const hash of [
    '#benchmarks/compare',
    '#benchmarks/compare?',
    '#benchmarks/evaluate?runs=run-a,run-b&base=run-a',
    '',
  ])
    assert.equal(readCompareLink(hash), null)
})

test('Entra links carry the same settings through a fixed, same-origin return', () => {
  const { hash } = compareLink(ids, 'run-a', full)
  const page = new URL('https://lab.example/?unrelated=leave-out#chat')
  assert.equal(comparisonShareUrl(page, hash, false), `${page.origin}/${hash}`)
  const login = new URL(comparisonShareUrl(page, hash, true))
  assert.equal(login.origin, page.origin)
  assert.equal(login.pathname, '/.auth/login/aad')
  assert.equal(login.hash, '')
  const redirect = login.searchParams.get('post_login_redirect_uri')
  assert.match(redirect ?? '', /^\/\?compare=/)
  const landed = comparisonReturnUrl(new URL(redirect ?? '', page))
  assert.equal(landed?.search, '')
  assert.equal(landed?.hash, hash)
  assert.deepEqual(opened(landed.hash), opened(hash))
  assert.equal(comparisonReturnUrl(landed), null)
})

test('malformed transport stays in Compare and an existing fragment takes precedence', () => {
  for (const search of [
    '?compare=',
    '?compare=elsewhere&compare=again',
    '?compare=%2F%2Fexample.net%2F',
    '?compare=steps%23benchmarks',
  ]) {
    const target = comparisonReturnUrl(new URL(`https://lab.example/${search}`))
    assert.ok(target)
    assert.equal(target.origin, 'https://lab.example')
    assert.equal(target.pathname, '/')
    assert.equal(target.search, '')
    problem(target.hash)
  }
  const existing = new URL(
    'https://lab.example/?compare=broken&other=keep#chat',
  )
  assert.equal(
    comparisonReturnUrl(existing)?.href,
    'https://lab.example/?other=keep#chat',
  )
})

test('a link that names no usable comparison says so', () => {
  for (const query of [
    'runs=run-a&base=run-a',
    'runs=run-a,run-b',
    'runs=run-a,run-b&base=run-c',
    'runs=run-a,run-a&base=run-a',
    'runs=a,b,c,d,e&base=a',
    'runs=run-a,what is the refund policy&base=run-a',
    'runs=run-a,run-b&runs=run-c,run-d&base=run-a',
    'view=table',
  ])
    problem(`#benchmarks/compare?${query}`)
  for (const vs of ['run-z', 'run-a'])
    assert.match(
      problem(`#benchmarks/compare?runs=run-a,run-b&base=run-a&vs=${vs}`),
      /compared run/,
    )
})

test('settings that can’t be used are named, not guessed', () => {
  const link = opened(
    '#benchmarks/compare?runs=run-a,run-b&base=run-a&view=grid&change=new' +
      '&check=nope&missed=both&sort=name&hide=change,baseline-time&extra=1',
  )
  assert.equal(link.view.view, 'summary')
  assert.deepEqual(link.view.filters, noFilters)
  assert.deepEqual(link.view.sort, firstView.sort)
  assert.deepEqual(link.view.hidden, ['baseline-time'])
  assert.deepEqual(link.view.linked?.toSorted(), [
    'a hidden column',
    'a setting the Lab doesn’t recognize',
    'the change filter',
    'the failed check filter',
    'the missed by filter',
    'the sort order',
    'the view',
  ])
  const hiddenSort = opened(
    '#benchmarks/compare?runs=run-a,run-b&base=run-a&sort=baseline-cost&order=desc&hide=baseline-cost',
  )
  assert.deepEqual(hiddenSort.view.sort, firstView.sort)
  assert.deepEqual(hiddenSort.view.linked, ['the sort order'])
})

test('a test a link can’t name stays missing instead of becoming another', () => {
  for (const query of [
    'case=case-1',
    'group=grounded&case=',
    'group=grounded&case=How do I get a refund?',
  ]) {
    const link = opened(
      `#benchmarks/compare?runs=run-a,run-b&base=run-a&view=side&${query}`,
    )
    assert.equal(link.view.test, missingTest, query)
  }
})

test('a repeat that can’t be read keeps the test and stays missing', () => {
  const link = opened(
    '#benchmarks/compare?runs=run-a,run-b&base=run-a&view=side&group=grounded&case=case-1&repeat=two',
  )
  assert.equal(link.view.test, JSON.stringify(['grounded', 'case-1']))
  assert.equal(link.view.repeat, missingRepeat)
})

test('a category is carried, or the link says its filter is missing', () => {
  const category = (value: string) =>
    compareLink(ids, 'run-a', {
      ...firstView,
      compared: 'run-b',
      filters: { ...noFilters, category: value },
    })
  const carried = category('Support/Billing (EU)')
  assert.deepEqual(carried.leftOut, [])
  assert.equal(
    opened(carried.hash).view.filters.category,
    'Support/Billing (EU)',
  )
  const dropped = category('Why was I charged?')
  assert.deepEqual(dropped.leftOut, ['the category filter'])
  assert.doesNotMatch(dropped.hash, /charged/)
  assert.deepEqual(opened(dropped.hash).view.linked, ['the category filter'])
})

test('a link never carries text as a test id', () => {
  const { hash, leftOut } = compareLink(ids, 'run-a', {
    ...full,
    test: JSON.stringify(['grounded', 'How do I get a refund?']),
  })
  assert.deepEqual(leftOut, ['the open test'])
  assert.doesNotMatch(hash, /refund/)
  assert.equal(opened(hash).view.test, missingTest)
})
