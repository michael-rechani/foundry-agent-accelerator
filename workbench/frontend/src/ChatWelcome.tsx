import { useState } from 'react'
import { Check } from 'lucide-react'
import { isDesignerId } from './agent-designer'
import { isAutoRouteId } from './auto-route'
import type { ImportedBlueprint } from './bundle-import'
import { previewBlurb } from './library-helpers'
import type { Agent, Config } from './workspace-config'

// What is in the message box: nothing, an example the app put there, or the
// person's own words.
export type DraftMode = 'empty' | 'example' | 'typed'

const DESIGNER_STARTERS = [
  {
    label: 'Sales follow-up assistant',
    text: 'Build an agent that drafts concise post-call follow-up emails for sales reps, lists next steps and owners, and never promises unapproved discounts or delivery dates.',
  },
  {
    label: 'HR onboarding Q&A',
    text: 'Build an agent that answers new-hire onboarding questions from supplied handbook excerpts, cites the exact policy section, and routes benefits or payroll exceptions to HR.',
  },
  {
    label: 'Meeting action-item tracker',
    text: 'Build an agent that turns messy meeting notes into a clean table of decisions, action items, owners, and due dates, flagging anything missing an owner or deadline.',
  },
] as const

// The first sentence of a starter gives a concise hover tooltip.
const outcome = (text: string) => {
  const flat = text.replace(/\s+/g, ' ').trim()
  return flat.match(/^.*?[.!?](?=\s|$)/)?.[0] ?? flat
}

// A small inline picture for agent-specific welcome pages.
function WelcomeArt() {
  return (
    <svg
      className="welcome-art"
      viewBox="0 0 160 112"
      width="160"
      height="112"
      aria-hidden="true"
      focusable="false"
    >
      <ellipse className="art-halo" cx="80" cy="60" rx="70" ry="46" />
      <rect
        className="art-bubble art-bubble-a"
        x="18"
        y="22"
        width="84"
        height="44"
        rx="12"
      />
      <path className="art-bubble art-bubble-a" d="M34 66l-2 14 16-14z" />
      <rect className="art-line" x="30" y="36" width="52" height="5" rx="2.5" />
      <rect className="art-line" x="30" y="48" width="36" height="5" rx="2.5" />
      <rect
        className="art-bubble art-bubble-b"
        x="66"
        y="54"
        width="76"
        height="38"
        rx="12"
      />
      <path className="art-bubble art-bubble-b" d="M126 92l2 12-14-12z" />
      <circle className="art-dot" cx="86" cy="73" r="3" />
      <circle className="art-dot" cx="98" cy="73" r="3" />
      <circle className="art-dot" cx="110" cy="73" r="3" />
      <path className="art-spark" d="M128 12l3 8 8 3-8 3-3 8-3-8-8-3 8-3z" />
    </svg>
  )
}

export function ChatWelcome({
  agent,
  isPreview,
  localPreview = false,
  landing = false,
  importedBlueprint = null,
  testAction,
  startupFailed = false,
}: {
  agent?: Agent
  isPreview: boolean
  localPreview?: boolean
  inProgress?: boolean
  // The default start screen: a plain question box, not an agent page.
  landing?: boolean
  importedBlueprint?: ImportedBlueprint | null
  testAction?: 'Test draft' | 'Try a message'
  // The Lab settings could not be loaded, so the page is not still connecting.
  startupFailed?: boolean
}) {
  const isDesigner = !!agent && isDesignerId(agent.id)

  if (isDesigner && importedBlueprint) {
    return (
      <div className="chat-welcome simple">
        <h1>Remix {importedBlueprint.spec.name}</h1>
        <p className="welcome-subtitle">
          Loaded from <code>{importedBlueprint.sourceFileName}</code>.{' '}
          {localPreview
            ? 'Review the draft or copy a prompt for a connected Lab.'
            : testAction
              ? `Select ${testAction} in the canvas to test without publishing, or tell me what to change.`
              : 'Ask for a change to see the next draft alongside this chat.'}
        </p>
      </div>
    )
  }

  if (isDesigner) {
    return (
      <div className="chat-welcome simple">
        <h1>Design a new agent</h1>
        <p className="welcome-subtitle">
          {localPreview
            ? 'Write a starting prompt or import a draft. Live design and testing need a connected Lab.'
            : 'Tell me the job. I’ll ask one question at a time, then show you a draft to try before publishing.'}
        </p>
      </div>
    )
  }

  if (isAutoRouteId(agent?.id)) {
    return (
      <div className="chat-welcome simple">
        <h1>{localPreview ? 'Explore Auto-Route' : 'How can I help?'}</h1>
        <p className="welcome-subtitle">
          {localPreview
            ? 'Pick an example to edit and copy into a connected Lab.'
            : 'Say hello, or let Auto-Route find the right agents.'}
        </p>
      </div>
    )
  }

  if (landing && agent) {
    return (
      <div className="chat-welcome simple">
        <h1>{agent.label}</h1>
        <p className="welcome-subtitle">{agent.description}</p>
      </div>
    )
  }

  return (
    <div className="chat-welcome">
      <WelcomeArt />
      {agent && isPreview && (
        <div className="welcome-tags">
          <span className="welcome-kind preview" title={previewBlurb}>
            Library preview
          </span>
        </div>
      )}
      <h1>
        {agent?.label ||
          (startupFailed
            ? 'Can’t reach your workspace'
            : 'Connecting to your workspace')}
      </h1>
      {agent && <p className="welcome-subtitle">{agent.description}</p>}
    </div>
  )
}

export function ChatStarters({
  agent,
  config,
  draftMode,
  imported = false,
  onPrompt,
}: {
  agent?: Agent
  config: Config | null
  draftMode: DraftMode
  imported?: boolean
  onPrompt: (text: string) => void
}) {
  const [chosen, setChosen] = useState<string>()
  if (!config || !agent || isAutoRouteId(agent.id) || draftMode === 'typed')
    return null

  const isDesigner = isDesignerId(agent.id)
  if (isDesigner && imported) return null

  const items: readonly { label: string; text: string }[] = isDesigner
    ? DESIGNER_STARTERS
    : agent.prompts
  if (!items.length) return null

  return (
    <div className="prompt-options" role="group" aria-label="Example prompts">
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
