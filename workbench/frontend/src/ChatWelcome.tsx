import { useState } from 'react'
import { Check, Route } from 'lucide-react'
import { isDesignerId } from './agent-designer'
import { autoRouteStarters, isAutoRouteId } from './auto-route'
import type { ImportedBlueprint } from './bundle-import'
import { previewBlurb } from './library-helpers'
import { firstAnswerLine } from './latency-expectations'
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

// A simple inline picture for the start screen: two chat bubbles and a spark.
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
  showShowcase = false,
  importedBlueprint = null,
}: {
  agent?: Agent
  isPreview: boolean
  inProgress?: boolean
  showShowcase?: boolean
  importedBlueprint?: ImportedBlueprint | null
}) {
  const isDesigner = !!agent && isDesignerId(agent.id)
  const expectation = isDesigner ? undefined : firstAnswerLine(agent?.id)

  if (isDesigner && importedBlueprint) {
    return (
      <div className="chat-welcome simple">
        <h1>Remix {importedBlueprint.spec.name}</h1>
        <p className="welcome-subtitle">
          Loaded from <code>{importedBlueprint.sourceFileName}</code>. Ask for
          changes below — every revision shows up live side by side.
        </p>
      </div>
    )
  }

  if (isDesigner) {
    return (
      <div className="chat-welcome simple">
        <h1>Design a new agent</h1>
        <p className="welcome-subtitle">
          Describe what you want in plain English — we&apos;ll shape the
          instructions together, test it live, and get it ready for Microsoft
          Foundry.
        </p>
      </div>
    )
  }

  if (showShowcase) {
    return (
      <div className="chat-welcome">
        <WelcomeArt />
        <h1>Try Microsoft Foundry agents</h1>
        <p className="welcome-subtitle">
          Pick a workflow below to chat or talk live. Not sure which agent? Let
          the Lab choose.
        </p>
        <p className="welcome-data-boundary">
          Use fictional data. No connection to your systems.
        </p>
        {expectation && <p className="welcome-expectation">{expectation}</p>}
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
      <h1>{agent?.label || 'Connecting to your workspace'}</h1>
      {agent && <p className="welcome-subtitle">{agent.description}</p>}
      {agent && (
        <p className="welcome-data-boundary">
          Use fictional data. No connection to your systems.
        </p>
      )}
      {expectation && <p className="welcome-expectation">{expectation}</p>}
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
  if (!config || !agent || draftMode === 'typed') return null

  const isDesigner = isDesignerId(agent.id)
  if (isDesigner && imported) return null
  const isAutoRoute = !isDesigner && isAutoRouteId(agent.id)

  const items: readonly { label: string; text: string; multi?: boolean }[] =
    isDesigner
      ? DESIGNER_STARTERS
      : isAutoRoute
        ? autoRouteStarters(config)
        : agent.prompts.map((prompt) => ({
            label: prompt.label,
            text: prompt.text,
          }))
  if (!items.length) return null

  return (
    <div
      className={
        isAutoRoute ? 'prompt-options prompt-options-auto' : 'prompt-options'
      }
      role="group"
      aria-label={
        isAutoRoute ? 'Quick prompts for automatic routing' : 'Example prompts'
      }
    >
      {isAutoRoute && (
        <span className="prompt-options-label">
          <Route size={13} aria-hidden="true" />
          <span>Try Auto-route</span>
        </span>
      )}
      {items.map((item) => {
        const selected = draftMode === 'example' && chosen === item.label
        const className = [
          selected ? 'selected' : '',
          item.multi ? 'is-multi' : '',
        ]
          .filter(Boolean)
          .join(' ')
        return (
          <button
            key={item.label}
            type="button"
            className={className || undefined}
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
