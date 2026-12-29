import {
  literalCheckWarning,
  looksLikeAnswerDescription,
} from './literal-check'

export function LiteralCheckPreview({
  value,
  id,
}: {
  value: string
  id?: string
}) {
  const phrase = value.trim()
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
      {looksLikeAnswerDescription(phrase) && (
        <p className="eval-hint eval-hint-bad">{literalCheckWarning}</p>
      )}
    </div>
  )
}
