import { useState, type ReactNode } from 'react'
import { Sparkles } from 'lucide-react'

export function LibraryHero({
  children,
  finder,
}: {
  children?: ReactNode
  finder?: ReactNode
}) {
  const [finderOpen, setFinderOpen] = useState(false)
  return (
    <header className="library-hero">
      <div className="library-hero-row">
        <div>
          <h1>Agent library</h1>
          <p>
            Preview a template with sample data, review what stays with a
            person, or create your own copy for Microsoft Foundry.
          </p>
        </div>
        {finder && (
          <button
            type="button"
            className="library-finder-toggle"
            aria-expanded={finderOpen}
            aria-controls="library-job-finder"
            onClick={() => setFinderOpen((open) => !open)}
          >
            <Sparkles size={15} aria-hidden="true" />
            <span>
              {finderOpen ? 'Hide job matcher' : 'Match by job description'}
            </span>
          </button>
        )}
      </div>
      {finder && finderOpen && (
        <div className="library-finder-drawer" id="library-job-finder">
          {finder}
        </div>
      )}
      {children}
    </header>
  )
}
