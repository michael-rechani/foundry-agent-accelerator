import { useRef } from 'react'
import {
  ArrowRight,
  Brain,
  Check,
  Cpu,
  LoaderCircle,
  Wrench,
  Zap,
  type LucideIcon,
} from 'lucide-react'
import { agentIcons, fallbackAgentIcon } from './agent-icons'
import type { AgentTemplate } from './agent-creation-client'

const profileIcons: Record<string, LucideIcon> = {
  reasoning: Brain,
  extraction: Zap,
  tool_calling: Wrench,
}

export function CreationTaskForm({
  templates,
  templateId,
  goal,
  busy,
  onPick,
  onTemplateId,
  onGoal,
  onPrepare,
  carryNote,
}: {
  templates: AgentTemplate[]
  templateId: string
  goal: string
  busy: boolean
  onPick: (template: AgentTemplate) => void
  onTemplateId: (id: string) => void
  onGoal: (goal: string) => void
  onPrepare: () => void
  // Says whether instructions accepted during testing will be used.
  carryNote?: string
}) {
  const goalField = useRef<HTMLTextAreaElement>(null)
  const picked = templates.find((item) => item.id === templateId)

  return (
    <>
      <section
        className="creation-template-group"
        aria-label="Starting templates"
      >
        <h2>Pick a starting point (optional)</h2>
        <div className="creation-templates">
          {templates.map((item) => {
            const Icon = agentIcons[item.id] ?? fallbackAgentIcon
            const ProfileIcon = profileIcons[item.model_profile.id] ?? Cpu
            const selected = templateId === item.id
            return (
              <button
                key={item.id}
                type="button"
                className="creation-template"
                aria-pressed={selected}
                data-profile={item.model_profile.id}
                disabled={busy}
                onClick={() => {
                  if (selected) {
                    onTemplateId('')
                  } else {
                    onPick(item)
                    goalField.current?.focus()
                    goalField.current?.scrollIntoView({ block: 'center' })
                  }
                }}
              >
                <span className="creation-template-icon" aria-hidden="true">
                  <Icon size={20} strokeWidth={1.8} />
                </span>
                {selected && (
                  <span className="creation-template-check" aria-hidden="true">
                    <Check size={14} strokeWidth={2.6} />
                  </span>
                )}
                <strong>{item.label}</strong>
                <span className="creation-template-description">
                  {item.description}
                </span>
                <span className="creation-template-meta">
                  <span className="creation-chip creation-chip-model">
                    <ProfileIcon size={12} aria-hidden="true" />
                    <span className="visually-hidden">Model: </span>
                    {item.model_profile.label}
                  </span>
                  <small className="creation-chip creation-chip-tools">
                    {!item.tools.length
                      ? 'Text & documents'
                      : item.tools.some((tool) =>
                            tool.name.startsWith('calculate_'),
                          )
                        ? 'Lookups + calculator'
                        : 'Built-in lookups'}
                  </small>
                </span>
              </button>
            )
          })}
        </div>
      </section>
      <form
        className="creation-form"
        onSubmit={(event) => {
          event.preventDefault()
          onPrepare()
        }}
      >
        {picked ? (
          <p className="creation-picked" role="status">
            <Check size={14} aria-hidden="true" />
            <span>Starting from {picked.label}.</span>
            <button
              type="button"
              className="inline-link"
              disabled={busy}
              onClick={() => onTemplateId('')}
            >
              Clear selection
            </button>
          </p>
        ) : (
          <p className="creation-help">
            Leave unselected to let the Lab match your description to the best
            starting point automatically.
          </p>
        )}
        <label>
          What should your agent help with?
          <textarea
            ref={goalField}
            rows={3}
            value={goal}
            disabled={busy}
            onChange={(event) => onGoal(event.target.value)}
            placeholder="For example: Help our team draft calm replies to delayed-order emails and flag when a refund needs manager approval."
          />
        </label>
        <small>{[...goal].length}/1200 characters (at least 10).</small>
        {carryNote && (
          <p className="creation-help" role="status">
            {carryNote}
          </p>
        )}
        <button
          className="creation-primary"
          disabled={
            busy ||
            !templates.length ||
            [...goal.trim()].length < 10 ||
            [...goal].length > 1200
          }
        >
          {busy ? (
            <LoaderCircle size={16} className="spin" />
          ) : (
            <ArrowRight size={16} />
          )}
          Review setup
        </button>
      </form>
    </>
  )
}
