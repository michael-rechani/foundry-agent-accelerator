import { useState, type ComponentProps } from 'react'
import {
  ArrowRight,
  Bot,
  Check,
  ChevronsUpDown,
  CircleDashed,
  Layers3,
  Sparkles,
} from 'lucide-react'
import { isDesignerId } from './agent-designer'
import { LabGuide } from './LabGuide'
import { agentKind, inProgressNote, previewBlurb } from './library-helpers'
import type { Agent, Config } from './workspace-config'

export type LabGuideProps = Omit<
  ComponentProps<typeof LabGuide>,
  'title' | 'initialTopic'
>

// What is in the message box: nothing, an example the app put there, or the
// person's own words.
export type DraftMode = 'empty' | 'example' | 'typed'

// Conversation starters for the general agent designer; they only fill the box.
const designerExamples = [
  'Help me design an agent that summarizes meeting notes.',
  'What kinds of agents can I build here?',
  'I want an agent that answers questions from a policy document.',
]

// The first sentence of a starter says what the agent will do with it.
const outcome = (text: string) => {
  const flat = text.replace(/\s+/g, ' ').trim()
  return flat.match(/^.*?[.!?](?=\s|$)/)?.[0] ?? flat
}

// One short line. Once the person types, the message box speaks for itself.
function welcomeHint(preview: boolean, draftMode: DraftMode) {
  if (preview)
    return draftMode === 'empty'
      ? 'Local preview: examples fill the message box. No model calls or saved records.'
      : draftMode === 'example'
        ? 'Local preview: your example is in the message box. Pick another to replace it. No model calls or saved records.'
        : 'Local preview. No model calls or saved records.'
  return draftMode === 'example'
    ? 'Your example is in the message box below. Edit it or press Send, or pick another to replace it.'
    : ''
}

export function ChatWelcome({
  agent,
  config,
  isPreview,
  inProgress = false,
  draftMode,
  lab,
  switchDisabled = false,
  onSwitch,
  onBrowse,
  onPrompt,
}: {
  agent?: Agent
  config: Config | null
  isPreview: boolean
  inProgress?: boolean
  draftMode: DraftMode
  // What the "What can I build here?" disclosure shows, written from the Lab's own lists.
  lab: LabGuideProps
  switchDisabled?: boolean
  onAsk?: () => void
  onSwitch: () => void
  onBrowse: () => void
  onPrompt: (text: string) => void
}) {
  const isDesigner = !!agent && isDesignerId(agent.id)
  const hint =
    !agent || isDesigner
      ? ''
      : welcomeHint(config?.mode === 'preview', draftMode)
  const [chosen, setChosen] = useState<string>()
  const [creating, setCreating] = useState(false)

  if (isDesigner) {
    return (
      <div className="chat-welcome simple">
        <span className="welcome-mark" aria-hidden="true">
          <Layers3 size={24} />
        </span>
        <h1>What agent do you want to build?</h1>
        <p className="welcome-subtitle">
          Describe a workflow to draft a new agent, or pick a ready agent to
          chat.
        </p>
        {!!config && draftMode !== 'typed' && (
          <>
            <div className="welcome-quick-actions">
              <button
                type="button"
                className="welcome-action-pill"
                disabled={switchDisabled}
                onClick={onSwitch}
              >
                <ChevronsUpDown size={15} aria-hidden="true" />
                <span>Choose an agent</span>
              </button>
              <button
                type="button"
                className="welcome-action-pill"
                onClick={onBrowse}
              >
                <Bot size={15} aria-hidden="true" />
                <span>Browse agents</span>
              </button>
            </div>
            <div className="prompt-options welcome-starters">
              {designerExamples.map((text) => {
                const selected = draftMode === 'example' && chosen === text
                return (
                  <button
                    key={text}
                    type="button"
                    className={selected ? 'selected' : undefined}
                    disabled={!config}
                    aria-pressed={selected}
                    onClick={() => {
                      setChosen(text)
                      onPrompt(text)
                    }}
                  >
                    <span>
                      <strong>{text}</strong>
                    </span>
                    {selected ? (
                      <Check size={15} aria-hidden="true" />
                    ) : (
                      <ArrowRight size={15} aria-hidden="true" />
                    )}
                  </button>
                )
              })}
            </div>
            <div className="welcome-footer-actions">
              <button
                type="button"
                className="welcome-simple-toggle"
                aria-expanded={creating}
                aria-controls="welcome-create"
                onClick={() => setCreating((value) => !value)}
              >
                <Sparkles size={14} aria-hidden="true" />
                What can I create?
              </button>
            </div>
            {creating && (
              <div className="welcome-create" id="welcome-create">
                <LabGuide
                  {...lab}
                  title="What can I create?"
                  initialTopic="agents"
                />
              </div>
            )}
          </>
        )}
      </div>
    )
  }

  return (
    <div className="chat-welcome">
      {agent && (
        <div className="welcome-tags">
          <span className={`welcome-kind${isPreview ? ' preview' : ''}`}>
            {agentKind(agent)}
          </span>
          {inProgress && (
            <span className="progress-pill" title={inProgressNote}>
              <CircleDashed size={12} aria-hidden="true" /> Not yet reviewed
            </span>
          )}
        </div>
      )}
      <h1>{agent?.label || 'Connecting to your workspace'}</h1>
      {agent && <p>{agent.description}</p>}
      {agent && inProgress && (
        <p className="welcome-preview-note">{inProgressNote}</p>
      )}
      {isPreview && <p className="welcome-preview-note">{previewBlurb}</p>}
      {draftMode !== 'typed' && !!agent?.prompts.length && (
        <>
          <h2 className="welcome-examples-title">Start with an example</h2>
          <div className="prompt-options">
            {agent.prompts.map((prompt, index) => {
              const selected =
                draftMode === 'example' && chosen === prompt.label
              return (
                <button
                  key={prompt.label}
                  className={selected ? 'selected' : undefined}
                  disabled={!config}
                  aria-label={prompt.label}
                  aria-pressed={selected}
                  aria-describedby={`welcome-prompt-${index}`}
                  onClick={() => {
                    setChosen(prompt.label)
                    onPrompt(prompt.text)
                  }}
                >
                  <span>
                    <strong>{prompt.label}</strong>
                    <small id={`welcome-prompt-${index}`}>
                      {outcome(prompt.text)}
                    </small>
                  </span>
                  {selected ? (
                    <Check size={15} aria-hidden="true" />
                  ) : (
                    <ArrowRight size={15} aria-hidden="true" />
                  )}
                </button>
              )
            })}
          </div>
        </>
      )}
      {!!config && draftMode !== 'typed' && (
        <div className="welcome-footer-actions">
          <button
            type="button"
            className="welcome-simple-toggle"
            aria-expanded={creating}
            aria-controls="welcome-create"
            onClick={() => setCreating((value) => !value)}
          >
            <Sparkles size={14} aria-hidden="true" />
            What can I create?
          </button>
          <button
            type="button"
            className="welcome-simple-toggle"
            disabled={switchDisabled}
            onClick={onSwitch}
          >
            <ChevronsUpDown size={14} aria-hidden="true" />
            Switch agent
          </button>
        </div>
      )}
      {creating && draftMode !== 'typed' && (
        <div className="welcome-create" id="welcome-create">
          <LabGuide {...lab} title="What can I create?" initialTopic="agents" />
        </div>
      )}
      {hint && <p className="welcome-hint">{hint}</p>}
    </div>
  )
}
