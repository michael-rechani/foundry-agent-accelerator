import { Fragment, useId, useState, type ReactNode } from 'react'
import { ArrowRight, Check, Mic, Square, X } from 'lucide-react'
import type { AgentSpec } from './agent-spec'
import { SpecBundleDownload } from './SpecBundleDownload'
import {
  VOICE_EDIT_LISTENING_NOTICE,
  useVoiceAuthoring,
} from './use-voice-authoring'
import {
  VOICE_AUTHORING_DISCLOSURE,
  VOICE_AUTHORING_UNAVAILABLE,
} from './voice-authoring'

// What the Agent designer's spec turns into. Every action is the person's
// choice: the downloads only save a file, voice edits only propose a diff until
// Apply changes is clicked, and the template button only opens Create agent
// with the task filled in, where nothing is made until the last step is
// confirmed.
export function AgentSpecCard({
  spec,
  templateLabel,
  carriesInstructions = false,
  onCreateFromTemplate,
  onApplySpec,
  build,
  tests,
}: {
  spec: AgentSpec
  templateLabel?: string
  // True when the person has accepted revised task instructions while testing.
  carriesInstructions?: boolean
  onCreateFromTemplate?: () => void
  // Called only after the person explicitly confirms a proposed voice edit.
  onApplySpec?: (next: AgentSpec) => void
  // Where the spec can be built into a real agent without leaving the chat.
  build?: ReactNode
  // Where the draft can be tried first, before anything is published.
  tests?: ReactNode
}) {
  const [localSpec, setLocalSpec] = useState<AgentSpec | null>(null)
  const currentSpec = onApplySpec ? spec : (localSpec ?? spec)
  const applySpec = onApplySpec ?? setLocalSpec
  const voice = useVoiceAuthoring(currentSpec, applySpec)
  const unavailableId = useId()

  const details = (
    [
      ['Inputs', currentSpec.inputs],
      ['Outputs', currentSpec.outputs],
      ['Human review', currentSpec.human_decision],
      ['Lookups needed', currentSpec.tools_needed.join(', ')],
    ] as const
  ).filter(([, value]) => value)

  const proposal =
    voice.outcome?.status === 'proposed' ? voice.outcome : undefined
  const confidencePct =
    proposal && typeof proposal.confidence === 'number'
      ? Math.max(0, Math.min(100, Math.round(proposal.confidence * 100)))
      : null

  const labGuidance = templateLabel
    ? `Uses the ${templateLabel} template. ${tests ? '' : 'Draft tests are unavailable. '}${build ? '' : 'Publishing is unavailable in this Lab.'}`
    : build || tests
      ? `Prompt-only: no tools, external lookups or automated test cases.${build ? '' : ' Publishing is unavailable in this Lab.'}`
      : 'Not publishable in this Lab — download below to run in your own Foundry project.'

  return (
    <section className="agent-spec" aria-label="Agent spec">
      <h4>{currentSpec.name}</h4>
      <p>{currentSpec.summary}</p>
      <p className="agent-spec-note">{labGuidance}</p>
      {(build || tests) && (
        <div className="agent-spec-next">
          <Fragment key={JSON.stringify(currentSpec)}>{tests}</Fragment>
          {build}
        </div>
      )}
      {currentSpec.instructions && (
        <div className="agent-spec-instructions">
          <h5>Instructions</h5>
          <p>{currentSpec.instructions}</p>
        </div>
      )}
      {!!details.length && (
        <details className="agent-spec-fold">
          <summary>Inputs, outputs and review</summary>
          <dl>
            {details.map(([label, value]) => (
              <div key={label}>
                <dt>{label}</dt>
                <dd>{value}</dd>
              </div>
            ))}
          </dl>
        </details>
      )}
      {voice.listening && (
        <div className="voice-author-live" role="status" aria-live="polite">
          <p>{VOICE_EDIT_LISTENING_NOTICE}</p>
          {voice.liveTranscript && (
            <p className="voice-author-heard">
              Heard so far: &ldquo;{voice.liveTranscript}&rdquo;
            </p>
          )}
        </div>
      )}
      {voice.outcome?.status === 'no-change' && voice.outcome.message && (
        <div
          className={`voice-author-feedback ${voice.outcome.reason}`}
          role="status"
          aria-live="polite"
        >
          <p>{voice.outcome.message}</p>
        </div>
      )}
      {voice.notice && (
        <p className="agent-spec-note voice-author-notice" role="status">
          {voice.notice}
        </p>
      )}
      {proposal && (
        <div
          className="voice-author-panel"
          role="group"
          aria-label="Proposed spec changes"
        >
          <h5>Proposed spec changes</h5>
          <p className="voice-author-transcript">
            Heard: &ldquo;{proposal.transcript}&rdquo;
            {confidencePct !== null && ` (${confidencePct}% confidence)`}
          </p>
          {proposal.hasConnectedRequest && (
            <p className="voice-author-warning" role="note">
              {proposal.requiresHumanApproval
                ? 'Live external actions aren’t connected in this Lab — added as human-reviewed rules instead.'
                : 'External systems aren’t connected in this Lab — recorded as lookup notes.'}
            </p>
          )}
          <ul
            className="voice-author-diff"
            aria-label="Proposed changes to the agent spec"
          >
            {proposal.changes.map((change) => (
              <li key={change.id} className="voice-diff-item">
                <div className="voice-diff-header">
                  <span className="voice-diff-field">{change.fieldLabel}</span>
                  <span className={`voice-diff-badge ${change.capability}`}>
                    {change.capabilityLabel}
                  </span>
                </div>
                <div className="voice-diff-lines">
                  {change.removed && (
                    <div className="voice-diff-line remove">
                      <span aria-hidden="true">− </span>
                      <span className="visually-hidden">Removed: </span>
                      <span>{change.removed}</span>
                    </div>
                  )}
                  {change.added && (
                    <div className="voice-diff-line add">
                      <span aria-hidden="true">+ </span>
                      <span className="visually-hidden">Added: </span>
                      <span>{change.added}</span>
                    </div>
                  )}
                </div>
                {change.note && (
                  <p className="agent-spec-note voice-diff-note">
                    {change.note}
                  </p>
                )}
              </li>
            ))}
          </ul>
          {!!proposal.unparsedClauses.length && (
            <p className="agent-spec-note">
              Left unchanged (not recognized as a spec edit):{' '}
              {proposal.unparsedClauses.join('; ')}
            </p>
          )}
          <p className="agent-spec-note">
            Nothing updates until you click Apply changes.
          </p>
          <div className="agent-spec-actions">
            <button
              type="button"
              className="library-primary voice-author-apply"
              onClick={voice.confirm}
            >
              <Check size={16} aria-hidden="true" /> Apply changes
            </button>
            <button
              type="button"
              className="library-secondary voice-author-discard"
              onClick={voice.discard}
            >
              <X size={16} aria-hidden="true" /> Discard
            </button>
          </div>
        </div>
      )}
      {/* Without a way to create it here, downloading is the main action. */}
      <details className="agent-spec-fold spec-section" open={!build}>
        <summary>More options</summary>
        <div className="agent-spec-actions">
          <button
            type="button"
            className={`library-secondary voice-author-button${voice.listening ? ' listening' : ''}`}
            disabled={!voice.supported}
            aria-pressed={voice.supported ? voice.listening : undefined}
            aria-describedby={!voice.supported ? unavailableId : undefined}
            title={
              voice.supported
                ? VOICE_AUTHORING_DISCLOSURE
                : VOICE_AUTHORING_UNAVAILABLE
            }
            onClick={voice.toggle}
          >
            {voice.listening ? (
              <>
                <Square size={16} aria-hidden="true" /> Stop dictating
              </>
            ) : (
              <>
                <Mic size={16} aria-hidden="true" /> Dictate edit
              </>
            )}
          </button>
          {templateLabel && onCreateFromTemplate && (
            <button
              type="button"
              className="library-secondary"
              onClick={onCreateFromTemplate}
            >
              Start from the {templateLabel} template{' '}
              <ArrowRight size={16} aria-hidden="true" />
            </button>
          )}
        </div>
        {!voice.supported && (
          <p
            id={unavailableId}
            className="agent-spec-note voice-author-unavailable"
          >
            {VOICE_AUTHORING_UNAVAILABLE}
          </p>
        )}
        {templateLabel && onCreateFromTemplate && carriesInstructions && (
          <p className="agent-spec-note">
            Includes the instructions you accepted while testing (you can switch
            back on the review step).
          </p>
        )}
        <SpecBundleDownload spec={currentSpec} primary={!build && !tests} />
      </details>
    </section>
  )
}
