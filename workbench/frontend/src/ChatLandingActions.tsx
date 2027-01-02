import { useId, useRef, useState } from 'react'
import { ChevronDown, Library, Route, Upload, Wand2 } from 'lucide-react'
import type { AutoRouteAgent } from './auto-route'
import { ACCEPTED_BLUEPRINT_EXTENSIONS } from './bundle-import'

export function ChatLandingActions({
  disabled,
  onOpenLibrary,
  autoRoute,
  onPrompt,
  onDesign,
  resumeDesign,
  onImportFile,
  onConnectFoundry,
}: {
  disabled: boolean
  onOpenLibrary?: () => void
  autoRoute?: AutoRouteAgent
  onPrompt: (text: string) => void
  onDesign?: () => void
  resumeDesign: boolean
  onImportFile?: (file: File) => void
  onConnectFoundry?: () => void
}) {
  const fileInputRef = useRef<HTMLInputElement | null>(null)
  const [expanded, setExpanded] = useState<'examples' | 'import' | null>(null)
  const examplesId = useId()
  const importId = useId()
  const importHint = useId()
  const examplesOpen = expanded === 'examples'
  const importOpen = expanded === 'import'

  function loadExample(text: string) {
    setExpanded(null)
    onPrompt(text)
  }

  return (
    <section className="landing-actions" aria-label="More ways to start">
      {autoRoute ? (
        <>
          <button
            type="button"
            className="landing-action"
            title="Load a routing example to edit before sending"
            disabled={disabled}
            onClick={() => loadExample(autoRoute.routingExample)}
          >
            <Route size={16} aria-hidden="true" />
            <strong>Try Auto-Route</strong>
          </button>
          {autoRoute.prompts.length > 0 && (
            <button
              type="button"
              className="landing-action"
              aria-expanded={examplesOpen}
              aria-controls={examplesOpen ? examplesId : undefined}
              disabled={disabled}
              onClick={() => setExpanded(examplesOpen ? null : 'examples')}
            >
              <Library size={16} aria-hidden="true" />
              <strong>Built-in examples</strong>
              <ChevronDown size={14} aria-hidden="true" />
            </button>
          )}
        </>
      ) : onOpenLibrary ? (
        <button
          type="button"
          className="landing-action"
          onClick={onOpenLibrary}
        >
          <Library size={16} aria-hidden="true" />
          <strong>Choose agent</strong>
        </button>
      ) : null}
      {onDesign && (!autoRoute || resumeDesign) && (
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
      )}
      {(onImportFile || onConnectFoundry) && (
        <button
          type="button"
          className="landing-action"
          aria-label="Import an agent"
          aria-describedby={importHint}
          aria-expanded={onConnectFoundry ? importOpen : undefined}
          aria-controls={importOpen ? importId : undefined}
          disabled={disabled}
          onClick={() => {
            if (onConnectFoundry) setExpanded(importOpen ? null : 'import')
            else fileInputRef.current?.click()
          }}
        >
          <Upload size={16} aria-hidden="true" />
          <strong>Import an agent</strong>
          <span id={importHint} className="visually-hidden">
            {onImportFile &&
              'Open a .agent-bundle.zip or .foundry-agent.json draft. '}
            {onConnectFoundry && 'Choose a released version for Quick Check. '}
            Nothing is published.
          </span>
          {onConnectFoundry && <ChevronDown size={14} aria-hidden="true" />}
        </button>
      )}
      {importOpen && onConnectFoundry && (
        <div
          id={importId}
          className="routing-examples"
          role="group"
          aria-label="Import source"
        >
          <p>
            {onImportFile
              ? 'Review instructions from a JSON file or Lab ZIP, or run a Quick Check on a released version.'
              : 'Choose a released version in your project for a Quick Check.'}
          </p>
          {onImportFile && (
            <button
              type="button"
              className="follow-up"
              disabled={disabled}
              onClick={() => fileInputRef.current?.click()}
            >
              From a file
            </button>
          )}
          <button
            type="button"
            className="follow-up"
            disabled={disabled}
            onClick={onConnectFoundry}
          >
            Already in Foundry
          </button>
        </div>
      )}
      {examplesOpen && autoRoute && autoRoute.prompts.length > 0 && (
        <div
          id={examplesId}
          className="routing-examples"
          role="group"
          aria-label="Built-in agent examples"
        >
          <p>Pick an example to edit. Auto-Route stays on.</p>
          {autoRoute.prompts.map(({ label, text }) => (
            <button
              key={label}
              type="button"
              className="follow-up"
              disabled={disabled}
              onClick={() => loadExample(text)}
            >
              {label}
            </button>
          ))}
        </div>
      )}
    </section>
  )
}
