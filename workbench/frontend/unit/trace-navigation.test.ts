import assert from 'node:assert/strict'
import test from 'node:test'
import {
  nextTreeMove,
  visibleSteps,
} from '../src/chat/trace/trace-navigation.ts'
import type { TraceStep } from '../src/chat/trace/trace-model.ts'

const step = (id: string, parentId: string | null, childIds: string[] = []) =>
  ({ id, parentId, childIds }) as TraceStep

const steps = [
  step('turn', null, ['a', 'b']),
  step('a', 'turn', ['a1']),
  step('a1', 'a'),
  step('b', 'turn'),
]

test('collapsed steps hide every descendant', () => {
  assert.deepEqual(
    visibleSteps({ steps }, new Set(['a'])).map((s) => s.id),
    ['turn', 'a', 'b'],
  )
  assert.deepEqual(
    visibleSteps({ steps }, new Set(['turn'])).map((s) => s.id),
    ['turn'],
  )
})

test('arrow keys walk the visible rows and expand or collapse', () => {
  const open = new Set<string>()
  const all = visibleSteps({ steps }, open)
  assert.deepEqual(nextTreeMove(all, open, 'turn', 'ArrowDown'), {
    focusId: 'a',
  })
  assert.equal(nextTreeMove(all, open, 'turn', 'ArrowUp'), null)
  assert.deepEqual(nextTreeMove(all, open, 'b', 'End'), { focusId: 'b' })
  assert.deepEqual(nextTreeMove(all, open, 'a', 'ArrowRight'), {
    focusId: 'a1',
  })
  assert.deepEqual(nextTreeMove(all, open, 'a', 'ArrowLeft'), {
    focusId: 'a',
    toggle: 'collapse',
  })
  assert.deepEqual(nextTreeMove(all, open, 'a1', 'ArrowLeft'), {
    focusId: 'a',
  })
  const closed = new Set(['a'])
  assert.deepEqual(
    nextTreeMove(visibleSteps({ steps }, closed), closed, 'a', 'ArrowRight'),
    { focusId: 'a', toggle: 'expand' },
  )
  assert.equal(nextTreeMove(all, open, 'b', 'ArrowRight'), null)
})
