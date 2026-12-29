export const literalCheckLabel = 'Words the answer must contain'

export const literalCheckHelp =
  'Enter one exact phrase to find (for example: 30 days). Capitalization does not matter. Leave blank to check only that the agent replies.'

export const literalCheckWarning =
  'This looks like a description of a good answer, not words from one. The answer must contain these exact words to pass, so a good answer that says it differently fails. Enter a short phrase the agent should actually say, such as 30 days. No judge-based check is available for these questions.'

// Verbs that describe what an answer does rather than quote it. Keep in step with DESCRIBING_VERBS in
// workbench/benchmark_core/suites.py.
const describingVerbs =
  /\b(?:describes?|explains?|mentions?|summari[sz]es?|states?|lists?|identif(?:y|ies)|includes?|offers|asks|provides|suggests|recommends|apologi[sz]es|confirms|acknowledges|tells|says|gives|refuses|declines|directs|escalates|informs|advises|reassures|outlines|clarifies|responds|should|must)\b/i

// More words than this reads as a sentence about the answer rather than words from it.
export const MAX_LITERAL_WORDS = 5

export function normalizeTypedCheckPhrase(value: string): string {
  // Match Python's strip() for accepted inputs; its extra C0 separators are rejected by the backend.
  return value.replace(/^\p{White_Space}+|\p{White_Space}+$/gu, '')
}

export function looksLikeAnswerDescription(value: string): boolean {
  const words = value.match(/[\p{L}\p{N}]+/gu) ?? []
  return (
    words.length > MAX_LITERAL_WORDS ||
    (words.length >= 2 && describingVerbs.test(words.slice(0, 3).join(' ')))
  )
}
