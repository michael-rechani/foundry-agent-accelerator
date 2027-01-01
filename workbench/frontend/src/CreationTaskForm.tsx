import { useId, useRef } from 'react'
import { ArrowRight, Check, LoaderCircle } from 'lucide-react'
import type { AgentTemplate } from './agent-creation-client'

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
  const hint = useId()
  const picked = templates.find((item) => item.id === templateId)

  return (
    <>
      <form
        className="creation-form"
        onSubmit={(event) => {
          event.preventDefault()
          onPrepare()
        }}
      >
        <label>
          What should your agent help with?
          <textarea
            ref={goalField}
            rows={3}
            value={goal}
            aria-describedby={hint}
            disabled={busy}
            onChange={(event) => onGoal(event.target.value)}
            placeholder="For example: Draft replies to delayed-order emails and flag refunds that need manager approval."
          />
        </label>
        <small id={hint}>
          {[...goal].length}/1200 characters (at least 10).
        </small>
        {carryNote && (
          <p className="creation-help" role="status">
            {carryNote}
          </p>
        )}
        <div className="creation-actions">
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
            Prepare draft
          </button>
          {picked && (
            <p className="creation-picked" role="status">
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
          )}
        </div>
      </form>
      <section
        className="creation-template-group"
        aria-label="Starting templates"
      >
        <h2>Choose a template (optional)</h2>
        <p className="creation-help">
          Select a template to try its example or keep the job you wrote.
        </p>
        <div className="creation-templates">
          {templates.map((item) => {
            const selected = templateId === item.id
            return (
              <button
                key={item.id}
                type="button"
                className="creation-template"
                aria-pressed={selected}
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
                  <span>
                    <span className="visually-hidden">Model: </span>
                    {item.model_profile.label}
                  </span>
                  <small>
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
    </>
  )
}
