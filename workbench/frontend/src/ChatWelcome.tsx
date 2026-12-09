import { useState } from 'react'
import { Check, CircleDashed } from 'lucide-react'
import { isDesignerId } from './agent-designer'
import type { ImportedBlueprint } from './bundle-import'
import {
  inProgressNote,
  previewBlurb,
  sampleReadinessLabel,
} from './library-helpers'
import type { Agent, Config } from './workspace-config'

// What is in the message box: nothing, an example the app put there, or the
// person's own words.
export type DraftMode = 'empty' | 'example' | 'typed'

// The first sentence of a starter gives a concise hover tooltip.
const outcome = (text: string) => {
  const flat = text.replace(/\s+/g, ' ').trim()
  return flat.match(/^.*?[.!?](?=\s|$)/)?.[0] ?? flat
}

export function ChatWelcome({
  agent,
  isPreview,
  inProgress = false,
  importedBlueprint = null,
}: {
  agent?: Agent
  isPreview: boolean
  inProgress?: boolean
  importedBlueprint?: ImportedBlueprint | null
}) {
  const isDesigner = !!agent && isDesignerId(agent.id)

  if (isDesigner && importedBlueprint) {
    return (
      <div className="chat-welcome simple">
        <h1>Remix {importedBlueprint.spec.name}</h1>
        <p className="welcome-subtitle">
          Loaded from <code>{importedBlueprint.sourceFileName}</code>. Ask for
          changes below — the Live Agent Canvas tracks every revision and diff
          side by side.
        </p>
      </div>
    )
  }

  if (isDesigner) {
    return (
      <div className="chat-welcome simple">
        <h1>What do you want to build?</h1>
        <p className="welcome-subtitle">
          Describe an agent in plain English — we&apos;ll shape its instructions
          together, test it here, and package it for Microsoft Foundry.
        </p>
      </div>
    )
  }

  return (
    <div className="chat-welcome">
      {agent && (isPreview || inProgress) && (
        <div className="welcome-tags">
          {isPreview && (
            <span className="welcome-kind preview" title={previewBlurb}>
              Library preview
            </span>
          )}
          {inProgress && (
            <span className="progress-pill" title={inProgressNote}>
              <CircleDashed size={12} aria-hidden="true" />{' '}
              {sampleReadinessLabel}
            </span>
          )}
        </div>
      )}
      <h1>{agent?.label || 'Connecting to your workspace'}</h1>
      {agent && <p className="welcome-subtitle">{agent.description}</p>}
      {agent && inProgress && (
        <p className="welcome-preview-note">{inProgressNote}</p>
      )}
      {isPreview && <p className="welcome-preview-note">{previewBlurb}</p>}
    </div>
  )
}

export function ChatStarters({
  agent,
  config,
  draftMode,
  onPrompt,
}: {
  agent?: Agent
  config: Config | null
  draftMode: DraftMode
  onPrompt: (text: string) => void
}) {
  const [chosen, setChosen] = useState<string>()
  if (!config || !agent || draftMode === 'typed' || isDesignerId(agent.id))
    return null

  const items = agent.prompts.map((prompt) => ({
    label: prompt.label,
    text: prompt.text,
  }))
  if (!items.length) return null

  return (
    <div className="prompt-options" aria-label="Example prompts">
      {items.map((item) => {
        const selected = draftMode === 'example' && chosen === item.label
        return (
          <button
            key={item.label}
            type="button"
            className={selected ? 'selected' : undefined}
            aria-pressed={selected}
            title={outcome(item.text)}
            onClick={() => {
              setChosen(item.label)
              onPrompt(item.text)
            }}
          >
            {selected && <Check size={14} aria-hidden="true" />}
            <span>{item.label}</span>
          </button>
        )
      })}
    </div>
  )
}
