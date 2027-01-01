import { useEffect, useId, useRef, useState } from 'react'
import { ArrowRight, LoaderCircle, Plus } from 'lucide-react'
import {
  CreationError,
  creationMessage,
  creationRequest,
  parseCreatedAgent,
  parseDraft,
  type CreatedAgent,
  type CreatePayload,
} from './agent-creation-client'
import { specGoal, type AgentSpec } from './agent-spec'
import { OperatorKeyField } from './OperatorKeyField'
import {
  clearPromptReceipt,
  promptFingerprint,
  promptOnlyId,
  readPromptReceipt,
  recoveryUnavailable,
  samePromptReceipt,
  savePromptReceipt,
  withPromptReceiptLock,
  type PromptReceipt,
} from './prompt-creation-recovery'
import { PromptAgentTry } from './PromptAgentTry'
import type { SpecTests } from './SpecTestPanel'
import type {
  Agent,
  CreationCapability,
  SignedInUser,
} from './workspace-config'

// What the chat needs to let a person finish an agent without leaving it.
export type SpecBuild = {
  capability: CreationCapability
  user?: SignedInUser | null
  onCreated: (record: CreatedAgent) => void
  onChat: (agent: Agent) => void
  onOpenMade: () => void
}

const stages: Record<string, string> = {
  creating: 'Publishing to Foundry',
  failed: 'Publishing did not finish',
  interrupted: 'Publishing was interrupted',
}

// Mirror the creation API's printable-name and JSON body limits before reserving a receipt.
const nonPrintableName = /[^\p{L}\p{M}\p{N}\p{P}\p{S} ]/u
const maxSetupBytes = 32768
const sampleRequestId = '00000000-0000-0000-0000-000000000000'

function promptPayload(
  id: string,
  name: string,
  instructions: string,
): CreatePayload {
  return {
    idempotency_key: id,
    template_id: promptOnlyId,
    name: name.trim(),
    instructions,
    confirm_cost: true,
  }
}

function problemText(problem: unknown) {
  return problem instanceof Error && problem.name !== 'AbortError'
    ? problem.message
    : 'The request did not finish. Remote work may continue; check the same request before trying again.'
}

async function readRecord(
  value: unknown,
  id: string,
  receipt: PromptReceipt | null,
) {
  const record = parseCreatedAgent(value)
  if (
    record.id !== id ||
    (receipt &&
      (record.template_id !== promptOnlyId ||
        (record.status !== 'deleted' &&
          (await promptFingerprint(
            receipt.id,
            record.name,
            record.instructions,
          )) !== receipt.fingerprint))) ||
    (record.template_id === promptOnlyId &&
      record.status === 'ready' &&
      (!record.version || Object.keys(record.agent?.tools ?? {}).length))
  )
    throw new Error(
      'The saved response does not match this creation request. No ready agent can be confirmed.',
    )
  return record
}

export function SpecBuildPanel({
  active = true,
  spec,
  templateId,
  templateLabel,
  build,
  instructions = null,
  promptTry,
  disabled = false,
}: {
  active?: boolean
  spec: AgentSpec
  templateId?: string
  templateLabel?: string
  build: SpecBuild
  // Task instructions the person accepted while testing this draft. They
  // replace the prepared ones so what was tested is what gets published.
  instructions?: string | null
  promptTry?: SpecTests
  disabled?: boolean
}) {
  const { capability, onCreated } = build
  const [open, setOpen] = useState(false)
  const [consent, setConsent] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [pending, setPending] = useState<CreatePayload | null>(null)
  const [receipt, setReceipt] = useState<PromptReceipt | null>(null)
  const [storageBlocked, setStorageBlocked] = useState(false)
  const [notSaved, setNotSaved] = useState(false)
  const [record, setRecord] = useState<CreatedAgent | null>(null)
  const [pollPaused, setPollPaused] = useState(false)
  const [name, setName] = useState(
    nonPrintableName.test(spec.name) ? '' : spec.name,
  )
  const [task, setTask] = useState(spec.instructions)
  const [testedTask, setTestedTask] = useState<string | null>(null)
  const [trying, setTrying] = useState(false)
  const lastSpec = useRef({ name: spec.name, instructions: spec.instructions })
  const submitting = useRef(false)
  const keyField = useRef<HTMLInputElement>(null)
  const validationId = useId()

  const [lastRevision, setLastRevision] = useState(instructions)
  if (instructions !== lastRevision) {
    setLastRevision(instructions)
    if (!pending) setConsent(false)
  }

  useEffect(() => {
    const previous = lastSpec.current
    if (
      previous.name === spec.name &&
      previous.instructions === spec.instructions
    )
      return
    lastSpec.current = { name: spec.name, instructions: spec.instructions }
    if (pending || record || receipt || busy || trying) return
    if (previous.name !== spec.name) {
      setName(nonPrintableName.test(spec.name) ? '' : spec.name)
      setConsent(false)
    }
    if (previous.instructions !== spec.instructions) {
      setTask(spec.instructions)
      setConsent(false)
    }
  }, [spec.name, spec.instructions, pending, record, receipt, busy, trying])
  const promptOnly = !templateId
  const validName =
    !!name.trim() && [...name].length <= 80 && !nonPrintableName.test(name)
  const validTask =
    [
      ...task.replace(
        // oxlint-disable-next-line no-control-regex -- Python str.strip also trims U+001C through U+001F.
        /^[\p{White_Space}\u001c-\u001f]+|[\p{White_Space}\u001c-\u001f]+$/gu,
        '',
      ),
    ].length >= 10 &&
    [...task].length <= 6000 &&
    !/[\0\p{Cs}]/u.test(task)
  const tooLarge =
    promptOnly &&
    validTask &&
    validName &&
    new TextEncoder().encode(
      JSON.stringify(promptPayload(sampleRequestId, name, task)),
    ).byteLength > maxSetupBytes
  const validSetup = validName && validTask && !tooLarge
  const minutes = Math.ceil(capability.publication_timeout_seconds / 60)
  const running = record?.status === 'creating'
  const recordId = record?.id

  useEffect(() => {
    if (!recordId || !running || pollPaused) return
    const id = recordId
    const abort = new AbortController()
    let timer: number | undefined
    async function poll() {
      try {
        const next = await readRecord(
          await creationRequest(`agents/${id}`, {}, abort.signal),
          id,
          receipt,
        )
        if (abort.signal.aborted) return
        setRecord(next)
        onCreated(next)
        if (next.status === 'creating')
          timer = window.setTimeout(() => void poll(), 3000)
      } catch (problem) {
        if (!abort.signal.aborted) {
          setError(problemText(problem))
          setPollPaused(true)
        }
      }
    }
    timer = window.setTimeout(() => void poll(), 3000)
    return () => {
      abort.abort()
      window.clearTimeout(timer)
    }
  }, [recordId, running, pollPaused, onCreated, receipt])

  function openReview() {
    if (promptOnly) {
      try {
        setReceipt(readPromptReceipt())
        setStorageBlocked(!navigator.locks)
        setError(navigator.locks ? '' : recoveryUnavailable)
      } catch {
        setStorageBlocked(true)
        setError(recoveryUnavailable)
      }
    }
    setOpen(true)
  }

  async function create() {
    if (
      submitting.current ||
      busy ||
      disabled ||
      trying ||
      !consent ||
      (promptOnly && (!validSetup || storageBlocked || (receipt && !notSaved)))
    )
      return
    const key = capability.requires_operator_key
      ? (keyField.current?.value ?? '')
      : ''
    if (capability.requires_operator_key && key.length < 32) {
      setError(
        'Enter the operator key (at least 32 characters) to create a real agent. Ask the Lab operator if you do not have it.',
      )
      keyField.current?.focus()
      return
    }
    if (typeof crypto.randomUUID !== 'function') {
      setError(
        'Open the Lab over HTTPS, or a localhost development connection, before creating an agent.',
      )
      return
    }
    submitting.current = true
    setBusy(true)
    setError('')
    try {
      let payload = pending
      let submittedReceipt: PromptReceipt | null = null
      if (promptOnly) {
        const id = receipt?.id ?? crypto.randomUUID()
        const candidate = promptPayload(id, name, task)
        const fingerprint = await promptFingerprint(
          id,
          candidate.name,
          candidate.instructions,
        )
        try {
          submittedReceipt = await withPromptReceiptLock(() => {
            const current = readPromptReceipt()
            if (!samePromptReceipt(current, receipt)) {
              if (!current) throw new Error(recoveryUnavailable)
              setReceipt(current)
              setPending(null)
              setNotSaved(false)
              setConsent(false)
              setError(
                'Another creation request is already in this browser. Check its status first.',
              )
              return null
            }
            if (current && fingerprint !== current.fingerprint) {
              setError(
                'Enter the original agent name and exact task instructions to retry this request. Nothing was sent.',
              )
              return null
            }
            const next = current ?? { id, fingerprint }
            savePromptReceipt(next)
            return next
          })
          if (!submittedReceipt) return
        } catch {
          setStorageBlocked(true)
          setError(recoveryUnavailable)
          return
        }
        setReceipt(submittedReceipt)
        setNotSaved(false)
        payload = candidate
        setPending(payload)
      } else if (!payload) {
        const draft = parseDraft(
          await creationRequest('agent-drafts', {
            method: 'POST',
            body: JSON.stringify({
              goal: specGoal(spec),
              template_id: templateId,
            }),
          }),
        )
        if (draft.template_id !== templateId)
          throw new Error(
            'The prepared setup does not match the template this spec points to.',
          )
        const name = [...spec.name].length <= 80 ? spec.name : draft.name
        payload = {
          idempotency_key: crypto.randomUUID(),
          template_id: draft.template_id,
          name: name.trim() ? name : draft.name,
          instructions: instructions ?? draft.instructions,
          confirm_cost: true,
        }
        setPending(payload)
      }
      const created = await readRecord(
        await creationRequest('agents', {
          method: 'POST',
          headers: key ? { 'X-Workbench-Creation-Key': key } : {},
          body: JSON.stringify(payload),
        }),
        `created-${payload.idempotency_key}`,
        submittedReceipt,
      )
      if (keyField.current) keyField.current.value = ''
      setRecord(created)
      setPending(null)
      setPollPaused(false)
      onCreated(created)
    } catch (problem) {
      if (
        !promptOnly &&
        problem instanceof CreationError &&
        [400, 403, 413].includes(problem.status)
      )
        setPending(null)
      setError(problemText(problem))
    } finally {
      submitting.current = false
      setBusy(false)
    }
  }

  async function refresh() {
    if (submitting.current || busy || (!pending && !record && !receipt)) return
    submitting.current = true
    setBusy(true)
    setError('')
    setNotSaved(false)
    try {
      const id =
        record?.id ?? `created-${receipt?.id ?? pending?.idempotency_key}`
      const next = await readRecord(
        await creationRequest(`agents/${id}`),
        id,
        receipt,
      )
      setRecord(next)
      setPending(null)
      setPollPaused(false)
      onCreated(next)
    } catch (problem) {
      if (
        receipt &&
        !record &&
        problem instanceof CreationError &&
        problem.status === 404
      ) {
        setNotSaved(true)
        setError(
          'No saved agent was found yet. The earlier request may still arrive. Only the same request can be retried.',
        )
      } else {
        setError(problemText(problem))
      }
    } finally {
      submitting.current = false
      setBusy(false)
    }
  }

  async function chat() {
    if (!record?.agent || submitting.current) return
    if (!promptOnly) {
      build.onChat(record.agent)
      return
    }
    submitting.current = true
    setBusy(true)
    setError('')
    try {
      const current = await readRecord(
        await creationRequest(`agents/${record.id}`),
        record.id,
        receipt,
      )
      setRecord(current)
      onCreated(current)
      if (current.status === 'ready' && current.agent)
        build.onChat(current.agent)
    } catch (problem) {
      setError(problemText(problem))
    } finally {
      submitting.current = false
      setBusy(false)
    }
  }

  async function finishRecovery() {
    if (
      submitting.current ||
      !receipt ||
      !record ||
      !['ready', 'deleted'].includes(record.status)
    )
      return
    submitting.current = true
    setBusy(true)
    try {
      await withPromptReceiptLock(() => clearPromptReceipt(receipt))
      setReceipt(null)
      setRecord(null)
      setConsent(false)
      setPending(null)
      setNotSaved(false)
      setName(nonPrintableName.test(spec.name) ? '' : spec.name)
      setTask(spec.instructions)
      setError('')
      setOpen(false)
    } catch {
      setError(
        'The creation receipt could not be cleared. No new request was sent.',
      )
    } finally {
      submitting.current = false
      setBusy(false)
    }
  }

  if (!capability.enabled) return null

  if (record) {
    const ready = record.status === 'ready' ? record.agent : null
    return (
      <div className="spec-build" role="group" aria-label="Create this agent">
        <p className="spec-build-status" role="status">
          {ready ? (
            <>
              <strong>{record.name}</strong> is ready in Foundry.
            </>
          ) : record.status === 'deleted' ? (
            'This saved agent was deleted.'
          ) : running ? (
            <>
              <LoaderCircle size={16} className="spin" aria-hidden="true" />{' '}
              {stages.creating}. This can take up to {minutes} minute
              {minutes === 1 ? '' : 's'}. You can keep chatting here.
            </>
          ) : (
            <>
              {stages[record.status] ?? 'Publishing did not finish'}.{' '}
              {record.error ? creationMessage(record.error) : ''}
            </>
          )}
        </p>
        <div className="agent-spec-actions">
          {ready && (
            <button
              type="button"
              className="library-primary"
              disabled={busy}
              onClick={() => void chat()}
            >
              Chat with it <ArrowRight size={16} aria-hidden="true" />
            </button>
          )}
          <button
            type="button"
            className="library-secondary"
            onClick={build.onOpenMade}
          >
            See it in Published agents
          </button>
          {!ready && (!running || (promptOnly && pollPaused)) && (
            <button
              type="button"
              className="library-secondary"
              disabled={busy}
              onClick={() => void refresh()}
            >
              Check its status
            </button>
          )}
          {receipt && (ready || record.status === 'deleted') && (
            <button
              type="button"
              className="inline-link"
              disabled={busy}
              onClick={() => void finishRecovery()}
            >
              Finish tracking this request
            </button>
          )}
        </div>
        {promptOnly &&
          (record.status === 'interrupted' || record.status === 'failed') && (
            <p>
              To reconcile the existing request, open Published agents and
              resume this saved agent. Do not create another one.
            </p>
          )}
        {ready && (
          <p className="agent-spec-note">
            It keeps costing money until an operator deletes it. Download the
            agent spec from More options to take it to your own Foundry project.
          </p>
        )}
        {error && (
          <p className="spec-build-error" role="alert">
            {error}
          </p>
        )}
      </div>
    )
  }

  const messageTest = promptOnly && promptTry && !pending && (
    <PromptAgentTry
      key={task}
      instructions={task}
      timeoutMs={promptTry.timeoutMs}
      active={promptTry.active}
      disabled={!validTask || busy || disabled}
      onRunning={setTrying}
      onTested={setTestedTask}
    />
  )

  if (!open)
    return (
      <>
        {messageTest}
        <div className="agent-spec-actions">
          <button
            type="button"
            className="library-secondary"
            disabled={disabled}
            onClick={openReview}
          >
            Review &amp; publish
          </button>
        </div>
      </>
    )

  const review = (
    <div className="spec-build" role="group" aria-label="Create this agent">
      <h5>
        {promptOnly
          ? 'Review prompt-only setup'
          : `Create ${spec.name} in Foundry`}
      </h5>
      {promptOnly ? (
        <>
          <p>
            Review the name and instructions. This agent has no external
            lookups.
          </p>
          <label className="spec-prompt-field">
            Agent name
            <input
              type="text"
              value={name}
              readOnly={busy || !!pending}
              aria-invalid={!validName}
              aria-describedby={!validName ? `${validationId}-name` : undefined}
              onChange={(event) => {
                setName(event.target.value)
                setConsent(false)
              }}
            />
          </label>
          {!validName && (
            <p id={`${validationId}-name`}>
              Enter an agent name with 1 to 80 printable characters on one line.
            </p>
          )}
          <label className="spec-prompt-field">
            Task instructions
            <textarea
              rows={6}
              value={task}
              readOnly={busy || trying || !!pending}
              aria-invalid={!validTask || tooLarge}
              aria-describedby={
                !validTask || tooLarge ? `${validationId}-task` : undefined
              }
              onChange={(event) => {
                setTask(event.target.value)
                setConsent(false)
              }}
            />
          </label>
          {!validTask && (
            <p id={`${validationId}-task`}>
              Enter 10 to 6,000 characters of task instructions without null
              characters or broken Unicode.
            </p>
          )}
          {tooLarge && (
            <p id={`${validationId}-task`}>
              These instructions are too large to submit. Shorten them or remove
              hidden control characters.
            </p>
          )}
          {testedTask !== null && task !== testedTask && (
            <p className="agent-spec-note" role="status">
              You edited these instructions after testing. Try another message
              to check the changes.
            </p>
          )}
          <p>
            Publishes to this shared Foundry project (visible to everyone in the
            Lab). This browser saves a request ID so you can recover if the page
            reloads.
          </p>
          {receipt && !pending && (
            <p>
              An earlier request is still in progress. Check its status first,
              or enter the same name and instructions to retry it.
            </p>
          )}
        </>
      ) : (
        <p>
          Publishes a real agent in this shared Foundry project using the{' '}
          <strong>{templateLabel}</strong> template. Nothing is created until
          you confirm below.
        </p>
      )}
      <ul>
        <li>
          Takes up to {minutes} minute{minutes === 1 ? '' : 's'} (Lab limit:{' '}
          {capability.max_agents} created agents).
        </li>
        <li>
          Hosted agents stay running — and accrue Azure charges — until an
          operator deletes them.
        </li>
        {instructions && (
          <li>
            Uses the revised instructions you accepted while testing (
            {[...instructions].length} characters).
          </li>
        )}
      </ul>
      {active && (
        <OperatorKeyField
          inputRef={keyField}
          disabled={busy || disabled || trying}
          required={capability.requires_operator_key}
          capability={capability}
          user={build.user}
        />
      )}
      <label className="creation-consent">
        <input
          type="checkbox"
          checked={consent}
          disabled={busy || disabled || trying}
          onChange={(event) => setConsent(event.target.checked)}
        />
        <span>
          I confirm creating a shared Foundry agent can incur hosting, build and
          model charges.
        </span>
      </label>
      {(pending || receipt) && (
        <p className="agent-spec-note">
          This request may already be saved. Retry the same request or check its
          status; do not start another. Request ID:{' '}
          <code>{receipt?.id ?? pending?.idempotency_key}</code>
          {pending &&
            instructions !== null &&
            pending.instructions !== instructions &&
            ' The saved request keeps the instructions it was sent with, not the ones you accepted since.'}
        </p>
      )}
      {error && (
        <p className="spec-build-error" role="alert">
          {error}
        </p>
      )}
      <div className="agent-spec-actions">
        <button
          type="button"
          className="library-primary spec-build-confirm"
          disabled={
            busy ||
            disabled ||
            trying ||
            !consent ||
            (promptOnly &&
              (!validSetup ||
                storageBlocked ||
                (receipt !== null && !notSaved)))
          }
          onClick={() => void create()}
        >
          {busy ? (
            <LoaderCircle size={16} className="spin" aria-hidden="true" />
          ) : (
            <Plus size={16} aria-hidden="true" />
          )}
          {pending || receipt
            ? 'Retry same creation request'
            : 'Create in Foundry'}
        </button>
        {(pending || receipt) && (
          <button
            type="button"
            className="library-secondary"
            disabled={busy}
            onClick={() => void refresh()}
          >
            Check creation status
          </button>
        )}
        <button
          type="button"
          className="inline-link"
          disabled={busy || trying || !!pending}
          onClick={() => {
            setOpen(false)
            setError('')
            setConsent(false)
          }}
        >
          Cancel
        </button>
      </div>
    </div>
  )
  return (
    <>
      {messageTest}
      {review}
    </>
  )
}
