import {
  literalCheckWarning,
  looksLikeAnswerDescription,
} from './literal-check'

export function LiteralCheckPreview({
  phrase,
  id,
}: {
  phrase: string
  id?: string
}) {
  return (
    <div id={id} aria-live="polite">
      <p className="eval-hint">
        {phrase ? (
          <>
            Answer contains:{' '}
            <code className="literal-check-phrase">“{phrase}”</code>
          </>
        ) : (
          'Answer present: checks only that the agent replies.'
        )}
      </p>
      {phrase.includes('\uFEFF') && (
        <p className="eval-hint">
          The phrase includes an invisible character (U+FEFF) that the answer
          must also contain.
        </p>
      )}
      {looksLikeAnswerDescription(phrase) && (
        <p className="eval-hint eval-hint-bad">{literalCheckWarning}</p>
      )}
    </div>
  )
}
