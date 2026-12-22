import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  WAIT_HINT_AFTER_SECONDS,
  waitingHint,
} from '../src/latency-expectations.ts'

describe('waitingHint', () => {
  const hint = (elapsed: number, followUp = false, delegates = false) =>
    waitingHint({ elapsed, followUp, delegates })

  it('stays empty until about 7 seconds, then shows the cold-start line', () => {
    assert.equal(WAIT_HINT_AFTER_SECONDS, 7)
    assert.equal(hint(0), '')
    assert.equal(hint(6), '')
    assert.equal(
      hint(7),
      'The first answer from a cold agent usually takes 10 to 20 seconds; follow-ups are faster.',
    )
    assert.equal(hint(7), hint(29))
  })

  it('uses a follow-up line once the chat has an answer', () => {
    assert.equal(hint(6, true), '')
    assert.match(
      hint(7, true),
      /Follow-up answers usually take 5 to 15 seconds/,
    )
  })

  it('admits when it is taking longer than usual', () => {
    assert.match(hint(30), /^Still working\./)
    assert.match(hint(120, true), /^Still working\./)
  })

  it('waits longer before worrying about agents that hand work to specialists', () => {
    assert.match(
      hint(7, false, true),
      /specialist agents usually takes 30 to 60 seconds/,
    )
    assert.match(hint(45, false, true), /specialist agents/)
    assert.match(hint(89, true, true), /specialist agents/)
    assert.match(hint(90, false, true), /^Still working\./)
  })
})
