import { useRef } from 'react'
import { Library, Route, Upload, Wand2 } from 'lucide-react'
import { ACCEPTED_BLUEPRINT_EXTENSIONS } from './bundle-import'

export function ChatLandingActions({
  disabled,
  onOpenLibrary,
  automatic,
  onAutoRoute,
  onDesign,
  resumeDesign,
  onImportFile,
}: {
  disabled: boolean
  onOpenLibrary: () => void
  automatic: boolean
  onAutoRoute?: () => void
  onDesign?: () => void
  resumeDesign: boolean
  onImportFile?: (file: File) => void
}) {
  const fileInputRef = useRef<HTMLInputElement | null>(null)
  return (
    <section className="landing-actions" aria-label="More ways to start">
      {onAutoRoute && (
        <button
          type="button"
          className="landing-action"
          aria-pressed={automatic}
          title={
            automatic
              ? 'Return to the default agent'
              : 'Let the Lab choose a specialist for each question'
          }
          disabled={disabled}
          onClick={onAutoRoute}
        >
          <Route size={16} aria-hidden="true" />
          <strong>Auto-Route</strong>
        </button>
      )}
      <button type="button" className="landing-action" onClick={onOpenLibrary}>
        <Library size={16} aria-hidden="true" />
        <strong>Choose agent</strong>
      </button>
      {onDesign && (
        <button
          type="button"
          className="landing-action"
          disabled={disabled}
          onClick={onDesign}
        >
          <Wand2 size={16} aria-hidden="true" />
          <strong>{resumeDesign ? 'Resume design' : 'Design an agent'}</strong>
        </button>
      )}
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
            className="landing-action landing-action-secondary"
            aria-describedby="landing-import-hint"
            disabled={disabled}
            onClick={() => fileInputRef.current?.click()}
          >
            <Upload size={16} aria-hidden="true" />
            <strong>Import an agent</strong>
            <span id="landing-import-hint" className="visually-hidden">
              Choose an exported .agent-bundle.zip or .foundry-agent.json file.
              Nothing is published.
            </span>
          </button>
        </>
      )}
    </section>
  )
}
