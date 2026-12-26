import type { ReactNode } from 'react'
import { LoaderCircle, Plus } from 'lucide-react'
import type {
  AgentDraft,
  AgentTemplate,
  CreatePayload,
} from './agent-creation-client'

export function CreationSetupReview({
  draft,
  template,
  templateModel,
  name,
  instructions,
  acceptedInstructions,
  consent,
  pending,
  busy,
  publishEnabled,
  readOnly = false,
  publishMinutes,
  validSetup,
  operatorKey,
  onChangeTask,
  onName,
  onInstructions,
  onConsent,
  onPublish,
  onCheck,
}: {
  draft: AgentDraft
  template?: AgentTemplate
  templateModel?: string | null
  name: string
  instructions: string
  // Instructions the person accepted while testing a draft, if they apply.
  acceptedInstructions?: string
  consent: boolean
  pending: CreatePayload | null
  busy: boolean
  publishEnabled: boolean
  readOnly?: boolean
  publishMinutes: number
  validSetup: boolean
  operatorKey: ReactNode
  onChangeTask: () => void
  onName: (value: string) => void
  onInstructions: (value: string) => void
  onConsent: (value: boolean) => void
  onPublish: () => void
  onCheck: () => void
}) {
  return (
    <section className="creation-setup" aria-label="Review agent setup">
      <div className="creation-setup-heading">
        <h2>Review your agent setup</h2>
        <button
          className="inline-link"
          disabled={busy || !!pending}
          onClick={onChangeTask}
        >
          Change task or template
        </button>
      </div>
      <p>
        Prepared from <strong>{template?.label}</strong> and your description.
        No agent has been created yet.
      </p>
      <label>
        Agent name
        <input
          value={name}
          disabled={busy || !!pending}
          onChange={(event) => onName(event.target.value)}
        />
      </label>
      {acceptedInstructions !== undefined &&
        instructions !== acceptedInstructions && (
          <p className="creation-notice" role="status">
            {instructions === draft.instructions
              ? 'These are the template\u2019s prepared instructions, not the ones you tested. '
              : 'You edited these instructions after testing. Review your changes carefully or test the updated wording before creating in Foundry. '}
            <button
              className="inline-link"
              disabled={busy || !!pending}
              onClick={() => onInstructions(acceptedInstructions)}
            >
              Use the tested text
            </button>
          </p>
        )}
      {acceptedInstructions !== undefined &&
        acceptedInstructions !== draft.instructions &&
        instructions === acceptedInstructions && (
          <p className="creation-help" role="status">
            These are the task instructions you accepted while testing, not the
            template&apos;s prepared text.{' '}
            <button
              className="inline-link"
              disabled={busy || !!pending}
              onClick={() => onInstructions(draft.instructions)}
            >
              Use the prepared text instead
            </button>
          </p>
        )}
      {acceptedInstructions === undefined &&
        instructions !== draft.instructions && (
          <p className="creation-notice" role="status">
            You edited the prepared instructions. Review your changes before
            creating in Foundry.{' '}
            <button
              className="inline-link"
              disabled={busy || !!pending}
              onClick={() => onInstructions(draft.instructions)}
            >
              Reset to prepared text
            </button>
          </p>
        )}
      <details className="creation-instructions-edit">
        <summary>
          Task instructions: {[...instructions].length.toLocaleString()}{' '}
          characters. Open to read or edit.
        </summary>
        <label>
          Task instructions
          <textarea
            rows={10}
            value={instructions}
            disabled={busy || !!pending}
            onChange={(event) => onInstructions(event.target.value)}
          />
        </label>
        <small>
          {[...instructions].length}/6000 instruction characters. Name: up to 80
          characters.
        </small>
      </details>
      <p className="creation-help">
        Most people leave the instructions as prepared. The template fixes the
        tools, guardrails, and model.
      </p>
      {template && (
        <p className="creation-help">
          <strong>What it won&apos;t do:</strong> {template.limits}
        </p>
      )}
      <details className="creation-about">
        <summary>How it works, tools and model</summary>
        {template && (
          <dl className="creation-explanation">
            <div>
              <dt>What to give it</dt>
              <dd>{template.input}</dd>
            </div>
            <div>
              <dt>What it returns</dt>
              <dd>{template.output}</dd>
            </div>
            <div>
              <dt>How it works</dt>
              <dd>{template.delegation}</dd>
            </div>
            <div>
              <dt>Model</dt>
              <dd>
                {templateModel ? (
                  <code>{templateModel}</code>
                ) : (
                  'Set by the Lab operator'
                )}
                {', chosen for '}
                <strong>{template.model_profile.label}</strong>
                {'. '}
                {template.model_profile.reason}
              </dd>
            </div>
          </dl>
        )}
        <h3>Tools</h3>
        {template?.tools.length ? (
          <ul className="creation-tool-list">
            {template.tools.map((tool) => (
              <li key={tool.name}>
                {tool.description}
                {tool.simulated && tool.name.startsWith('calculate_')
                  ? ' (calculation)'
                  : ''}
                <code className="hood-only"> {tool.name}</code>
              </li>
            ))}
          </ul>
        ) : (
          <p className="creation-help">No tools or external integrations.</p>
        )}
        <h3>Example input</h3>
        <pre>{draft.sample_input}</pre>
      </details>
      {operatorKey}
      {!readOnly && (
        <>
          <div className="creation-costs">
            <h3>Before you publish</h3>
            <ul>
              <li>
                Publishing takes up to {publishMinutes} minute
                {publishMinutes === 1 ? '' : 's'}.
              </li>
              <li>
                Hosted agents stay running — and accrue Azure charges — until
                someone deletes them (closing this page doesn&apos;t stop them).
              </li>
              <li>Each chat message also uses the configured model.</li>
            </ul>
          </div>
          <label className="creation-consent">
            <input
              type="checkbox"
              checked={consent}
              disabled={busy || !!pending}
              onChange={(event) => onConsent(event.target.checked)}
            />
            <span>
              I confirm creating a shared Foundry agent can incur hosting, build
              and model charges.
            </span>
          </label>
          {pending && (
            <p className="creation-notice">
              This request may already be saved. Check its status or retry the
              same request; do not create another copy. Request ID:{' '}
              <code>{pending.idempotency_key}</code>
            </p>
          )}
          <div className="creation-actions">
            <button
              className="creation-primary"
              onClick={onPublish}
              disabled={busy || !publishEnabled || !validSetup || !consent}
            >
              {busy ? (
                <LoaderCircle size={16} className="spin" />
              ) : (
                <Plus size={16} />
              )}
              {pending ? 'Retry same creation request' : 'Create in Foundry'}
            </button>
            {pending && (
              <button
                className="creation-secondary"
                disabled={busy}
                onClick={onCheck}
              >
                Check creation status
              </button>
            )}
          </div>
        </>
      )}
    </section>
  )
}
