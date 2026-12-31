import { useEffect, useState } from 'react'
import { Check, Link2 } from 'lucide-react'
import { viewHashes } from '../../navigation'
import { comparisonShareUrl } from './compare-link'

// Keeps the address in step with what's on screen, and copies it.
export function CopyLink({
  hash,
  leftOut,
  opened,
  entraSignIn,
}: {
  hash: string
  leftOut: string[]
  // The view is still exactly what a link asked for.
  opened: boolean
  entraSignIn: boolean
}) {
  const [copied, setCopied] = useState<{ url: string; ok: boolean } | null>(
    null,
  )
  const url = comparisonShareUrl(
    new URL(window.location.href),
    hash,
    entraSignIn,
  )
  useEffect(() => {
    const current = window.location.hash
    if (current.split('?')[0] !== viewHashes.compare) return
    // A link just opened stays as it arrived, so reloading it says the same things again.
    if (opened && current.includes('?')) return
    // Replaced, never pushed, so Back still leaves Compare in one step.
    window.history.replaceState(window.history.state, '', hash)
  }, [hash, opened])
  // A message about a link to an earlier view would be wrong now.
  const said = copied?.url === url ? copied : null
  const copy = async () => {
    setCopied(null)
    try {
      await navigator.clipboard.writeText(url)
      setCopied({ url, ok: true })
    } catch {
      setCopied({ url, ok: false })
    }
  }
  return (
    <div className="cmp-copy">
      <p role="status">
        {said &&
          (said.ok
            ? 'Link copied.'
            : 'The browser didn’t allow copying. Copy the link from the box.') +
            (leftOut.length
              ? ` It doesn’t include ${leftOut.join(' or ')}.`
              : '')}
      </p>
      {said && !said.ok && (
        <input
          aria-label="Link to this view"
          readOnly
          value={url}
          onFocus={(event) => event.target.select()}
        />
      )}
      <button type="button" className="ev-button" onClick={() => void copy()}>
        {said?.ok ? (
          <Check size={15} aria-hidden="true" />
        ) : (
          <Link2 size={15} aria-hidden="true" />
        )}
        Copy link
      </button>
    </div>
  )
}
