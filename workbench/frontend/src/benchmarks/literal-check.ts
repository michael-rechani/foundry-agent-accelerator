export const literalCheckLabel = 'Words the answer must contain'

export const literalCheckHelp =
  'Enter one exact phrase to find (for example: 30 days). Capitalization does not matter. Leave blank to check only that the agent replies.'

export const literalCheckWarning =
  'This looks like a description of a good answer, not words from one. The answer must contain these exact words to pass, so a good answer that says it differently fails. Enter a short phrase the agent should actually say, such as 30 days. No judge-based check is available for these questions.'

// Words are matched whole after lowercasing A-Z only, so the page and the Lab agree on every Unicode word. Keep in
// step with workbench/benchmark_core/suites.py.
// Verbs that only describe an answer, anywhere in its first three words.
const describingVerb =
  /^(?:describes?|explains?|mentions?|summari[sz]es?|identif(?:y|ies)|apologi[sz]es|acknowledges|recommends|suggests|clarifies|reassures|escalates|informs|advises|confirms|responds|provides|refuses|declines)$/
// Verbs that are also everyday nouns ("United States", "list price"): only as the first word.
const leadingVerb =
  /^(?:states|lists|includes|offers|asks|tells|says|gives|directs|outlines|should|must)$/

const asciiLower = (word: string) =>
  word.replace(/[A-Z]/g, (letter) => letter.toLowerCase())

// More words than this reads as a sentence about the answer rather than words from it.
export const MAX_LITERAL_WORDS = 5

export function normalizeTypedCheckPhrase(value: string): string {
  // Match Python's strip() for accepted inputs; its extra C0 separators are rejected by the backend.
  return value.replace(/^\p{White_Space}+|\p{White_Space}+$/gu, '')
}

export function looksLikeAnswerDescription(value: string): boolean {
  const words = (value.match(/[\p{L}\p{N}]+/gu) ?? []).map(asciiLower)
  return (
    words.length > MAX_LITERAL_WORDS ||
    (words.length >= 2 &&
      (leadingVerb.test(words[0]) ||
        words.slice(0, 3).some((word) => describingVerb.test(word))))
  )
}
