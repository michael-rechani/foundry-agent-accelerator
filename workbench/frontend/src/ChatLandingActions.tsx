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
}: {
  disabled: boolean
  onOpenLibrary: () => void
  autoRoute?: AutoRouteAgent
  onPrompt: (text: string) => void
  onDesign?: () => void
  resumeDesign: boolean
  onImportFile?: (file: File) => void
}) {
  const fileInputRef = useRef<HTMLInputElement | null>(null)
  const [expanded, setExpanded] = useState(false)
  const examplesId = useId()

  function loadExample(text: string) {
    setExpanded(false)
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
              aria-expanded={expanded}
              aria-controls={expanded ? examplesId : undefined}
              disabled={disabled}
              onClick={() => setExpanded(!expanded)}
            >
              <Library size={16} aria-hidden="true" />
              <strong>Built-in examples</strong>
              <ChevronDown size={14} aria-hidden="true" />
            </button>
          )}
        </>
      ) : (
        <button
          type="button"
          className="landing-action"
          onClick={onOpenLibrary}
        >
          <Library size={16} aria-hidden="true" />
          <strong>Choose agent</strong>
        </button>
      )}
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
            aria-label="Import an agent"
            aria-describedby="landing-import-hint"
            title="Open an exported .agent-bundle.zip or .foundry-agent.json as a draft in Design"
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
      {expanded && autoRoute && autoRoute.prompts.length > 0 && (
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
