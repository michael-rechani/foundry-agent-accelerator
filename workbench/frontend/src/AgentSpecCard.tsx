import { useId, useState, type ReactNode } from 'react'
import { ArrowRight, Check, Download, Mic, Square, X } from 'lucide-react'
import { specDefinition, specFileName, type AgentSpec } from './agent-spec'
import { saveFile } from './save-file'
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

  const details: [string, string][] = [
    ['Takes in', currentSpec.inputs],
    ['Returns', currentSpec.outputs],
    ['Task instructions', currentSpec.instructions],
    ['A person decides', currentSpec.human_decision],
    ['Needs lookups', currentSpec.tools_needed.join(', ')],
  ]

  const proposal =
    voice.outcome?.status === 'proposed' ? voice.outcome : undefined
  const confidencePct =
    proposal && typeof proposal.confidence === 'number'
      ? Math.max(0, Math.min(100, Math.round(proposal.confidence * 100)))
      : null

  return (
    <section className="agent-spec" aria-label="Agent spec">
      <h4>{currentSpec.name}</h4>
      <p>{currentSpec.summary}</p>
      <dl>
        {details
          .filter(([, value]) => value)
          .map(([label, value]) => (
            <div key={label}>
              <dt>{label}</dt>
              <dd>{value}</dd>
            </div>
          ))}
      </dl>
      <div className="agent-spec-actions">
        <button
          type="button"
          className="library-secondary"
          onClick={() =>
            saveFile(
              specFileName(currentSpec),
              JSON.stringify(specDefinition(currentSpec), null, 2) + '\n',
              'application/json',
            )
          }
        >
          <Download size={16} aria-hidden="true" /> Download agent spec
        </button>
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
            Start from {templateLabel} in Create agent{' '}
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
                ? 'Connected systems and automatic actions are not enabled in the Lab. Requested external actions were turned into human-reviewed draft rules only.'
                : 'Connected external systems are not enabled in the Lab. Requested connections are recorded as draft lookup notes only.'}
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
            Nothing in the agent spec changes until you click Apply changes.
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
      {templateLabel && onCreateFromTemplate && carriesInstructions && (
        <p className="agent-spec-note">
          The task instructions you accepted while testing come with it. You can
          switch back to the template&apos;s prepared text on the review step.
        </p>
      )}
      {tests}
      {build}
      <SpecBundleDownload spec={currentSpec} />
      {!currentSpec.closest_template && (
        <p className="agent-spec-note">
          No built-in template matches this idea.{' '}
          {build
            ? 'The in-Lab option is prompt-only; it does not add any of the listed lookups or sources.'
            : 'In-Lab creation is not available here. You can still download the draft or a ready-to-deploy agent for your own Foundry project.'}
        </p>
      )}
      <p className="agent-spec-note">
        {currentSpec.tools_needed.length ? (
          <>
            Draft only: this file uses a model placeholder and does not
            configure the listed lookups or document sources. Set them up in
            Foundry, then test the agent before relying on it.
          </>
        ) : (
          <>
            Draft only: this file uses a model placeholder and configures no
            tools. Choose a model deployment in Foundry, then test the agent
            before relying on it.
          </>
        )}
      </p>
    </section>
  )
}
