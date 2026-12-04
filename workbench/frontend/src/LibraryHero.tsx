import { useState, type ReactNode } from 'react'
import { HelpCircle, Sparkles } from 'lucide-react'

export function LibraryHero({
  children,
  finder,
  guide,
}: {
  children?: ReactNode
  finder?: ReactNode
  guide?: ReactNode
}) {
  const [panel, setPanel] = useState<'finder' | 'guide' | null>(null)
  return (
    <header className="library-hero">
      <div className="library-hero-row">
        <div>
          <h1>Agent library</h1>
          <p>
            Browse starter blueprints and ready-to-use agents. Open any
            blueprint in Chat to customize and export it for Microsoft Foundry.
          </p>
        </div>
        {(finder || guide) && (
          <div className="library-hero-tools">
            {guide && (
              <button
                type="button"
                className="library-finder-toggle"
                aria-expanded={panel === 'guide'}
                aria-controls="library-lab-guide"
                onClick={() =>
                  setPanel((current) => (current === 'guide' ? null : 'guide'))
                }
              >
                <HelpCircle size={15} aria-hidden="true" />
                <span>What can I create?</span>
              </button>
            )}
            {finder && (
              <button
                type="button"
                className="library-finder-toggle"
                aria-expanded={panel === 'finder'}
                aria-controls="library-job-finder"
                onClick={() =>
                  setPanel((current) =>
                    current === 'finder' ? null : 'finder',
                  )
                }
              >
                <Sparkles size={15} aria-hidden="true" />
                <span>
                  {panel === 'finder'
                    ? 'Hide job matcher'
                    : 'Match by job description'}
                </span>
              </button>
            )}
          </div>
        )}
      </div>
      {guide && panel === 'guide' && (
        <div className="library-finder-drawer" id="library-lab-guide">
          {guide}
        </div>
      )}
      {finder && panel === 'finder' && (
        <div className="library-finder-drawer" id="library-job-finder">
          {finder}
        </div>
      )}
      {children}
    </header>
  )
}
