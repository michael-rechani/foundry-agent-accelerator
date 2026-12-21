import { useRef } from 'react'
import { Library, Upload } from 'lucide-react'
import { ACCEPTED_BLUEPRINT_EXTENSIONS } from './bundle-import'

// Two quiet ways in from the empty chat: browse the sample agents, or open an
// exported agent blueprint with the same import the designer uses.
export function ChatLandingActions({
  disabled,
  onOpenLibrary,
  onImportFile,
}: {
  disabled: boolean
  onOpenLibrary: () => void
  onImportFile?: (file: File) => void
}) {
  const fileInputRef = useRef<HTMLInputElement | null>(null)
  return (
    <section className="landing-actions" aria-label="More ways to start">
      <button
        type="button"
        className="landing-action"
        aria-describedby="landing-sample-hint"
        onClick={onOpenLibrary}
      >
        <Library size={18} aria-hidden="true" />
        <span className="landing-action-text">
          <strong>Try a sample agent</strong>
          <span id="landing-sample-hint">
            Browse ready-made agents and chat with one.
          </span>
        </span>
      </button>
      {onImportFile && (
        <>
          <input
            ref={fileInputRef}
            type="file"
            accept={ACCEPTED_BLUEPRINT_EXTENSIONS}
            className="visually-hidden"
            tabIndex={-1}
            aria-hidden="true"
            onChange={(event) => {
              const file = event.target.files?.[0]
              event.target.value = ''
              if (file) onImportFile(file)
            }}
          />
          <button
            type="button"
            className="landing-action"
            aria-describedby="landing-import-hint"
            disabled={disabled}
            onClick={() => fileInputRef.current?.click()}
          >
            <Upload size={18} aria-hidden="true" />
            <span className="landing-action-text">
              <strong>Import an agent</strong>
              <span id="landing-import-hint">
                Remix an exported .agent-bundle.zip or .foundry-agent.json.
                Nothing is published.
              </span>
            </span>
          </button>
        </>
      )}
    </section>
  )
}
