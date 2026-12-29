import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  looksLikeAnswerDescription,
  normalizeTypedCheckPhrase,
} from '../src/benchmarks/literal-check.ts'

it('trims surrounding whitespace like the scorer without stripping U+FEFF', () => {
  assert.equal(
    normalizeTypedCheckPhrase('\u0085 \uFEFF30 days \u00A0'),
    '\uFEFF30 days',
  )
  assert.equal(normalizeTypedCheckPhrase(' \u0085 '), '')
  assert.equal(normalizeTypedCheckPhrase(' \uFEFF '), '\uFEFF')
})

describe('looksLikeAnswerDescription', () => {
  it('flags description verbs near the start, regardless of casing and punctuation', () => {
    for (const phrase of [
      'Describes the document types it supports',
      'The answer EXPLAINS eligibility',
      '“Mentions receipts”',
    ]) {
      assert.equal(looksLikeAnswerDescription(phrase), true, phrase)
    }
  })

  it('flags a long phrase without a description verb', () => {
    assert.equal(
      looksLikeAnswerDescription(
        'The refund period for all standard orders is thirty calendar days',
      ),
      true,
    )
  })

  it('flags short descriptions of what a support answer does', () => {
    for (const phrase of [
      'Offers refund or replacement and asks for a photo',
      'Offers a refund',
      'Asks for the order number',
      'Should apologize first',
      'Refund within thirty days of purchase',
    ]) {
      assert.equal(looksLikeAnswerDescription(phrase), true, phrase)
    }
  })

  it('leaves literal ids and short product phrases alone', () => {
    for (const phrase of [
      'ACCT-DEMO-4091',
      'order number',
      'Special refund window',
      'photo of the damage',
      // Unicode words: never a verb, whatever their case or accents, as in the Lab.
      'listés ici',
      'İncludes taxes',
      // Verbs that are also nouns count only as the first word, as in the Lab.
      'United States',
      'list price',
      'price lists',
    ]) {
      assert.equal(looksLikeAnswerDescription(phrase), false, phrase)
    }
  })

  it('leaves blank fields, short phrases, and partial verb matches alone', () => {
    for (const phrase of [
      '  ',
      '30 days',
      'PDF and Word',
      'listserv settings',
      'policy summary',
    ]) {
      assert.equal(looksLikeAnswerDescription(phrase), false, phrase)
    }
  })
})
