export const literalCheckLabel = 'Words the answer must contain'

export const literalCheckHelp =
  'Enter one exact phrase to find (for example: 30 days). Capitalization does not matter. Leave blank to check only that the agent replies.'

export const literalCheckWarning =
  'This looks like a description of a good answer. Enter a short phrase the agent should actually say. No judge-based check is available for these questions.'

export function looksLikeAnswerDescription(value: string): boolean {
  const words = value.trim().match(/[\p{L}\p{N}]+/gu) ?? []
  return (
    words.length >= 8 ||
    (words.length >= 2 &&
      /\b(?:describes?|explains?|mentions?|summari[sz]es?|states?|lists?|identif(?:y|ies)|includes?)\b/i.test(
        words.slice(0, 3).join(' '),
      ))
  )
}
