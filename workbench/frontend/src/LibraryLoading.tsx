import type { ReactNode } from 'react'
import { Search } from 'lucide-react'
import { LibraryHero } from './LibraryHero'

// Grey shapes in the same places as the real page, so nothing jumps when the
// agents arrive. They do not animate, which keeps a remote desktop quiet.
export function LibraryLoading({
  finder,
}: {
  onDemos?: () => void
  finder?: ReactNode
}) {
  return (
    <>
      <p role="status" className="visually-hidden">
        Loading the agent library...
      </p>
      <LibraryHero finder={finder} />
      <div className="library-browse-shell" aria-hidden="true">
        <div className="library-filter-strip">
          <div className="library-search">
            <Search size={16} />
            <div className="library-bar library-bar-search" />
          </div>
          {[1, 2, 3, 4].map((pill) => (
            <div key={pill} className="library-bar library-bar-pill" />
          ))}
        </div>
        <div className="library-results-toolbar">
          <div className="library-results-head">
            <h2 className="library-bar-count">&nbsp;</h2>
            <span>&nbsp;</span>
          </div>
          <div className="library-bar library-bar-switch" />
        </div>
        <ul className="library-grid">
          {Array.from({ length: 6 }, (_, card) => (
            <li key={card}>
              <div className="library-placeholder">
                <div className="library-card-head">
                  <div className="library-bar library-bar-icon" />
                  <div className="library-bar library-bar-title" />
                </div>
                <div className="library-bar library-bar-line" />
                <div className="library-bar library-bar-line" />
                <div className="library-bar library-bar-line library-bar-short" />
                <div className="library-bar library-bar-pills" />
              </div>
            </li>
          ))}
        </ul>
      </div>
    </>
  )
}
