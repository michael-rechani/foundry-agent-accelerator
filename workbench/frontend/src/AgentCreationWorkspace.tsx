import { useEffect, useRef, useState } from 'react'
import { CircleAlert, Plus, RefreshCw } from 'lucide-react'
import type {
  Agent,
  CreationCapability,
  SignedInUser,
} from './workspace-config'
import {
  canManageAgent,
  canPublishAgent,
  isEntraAuth,
  isEntraReadOnly,
  ownerDetail,
} from './entra-access'
import {
  CreationError,
  creationRequest,
  parseCreatedAgent,
  parseDraft,
  type AgentDraft,
  type AgentTemplate,
  type CreatedAgent,
  type CreatedAgentState,
  type CreatePayload,
} from './agent-creation-client'
import { OperatorKeyField } from './OperatorKeyField'
import { crumbs } from './navigation'
import { CreationTaskForm } from './CreationTaskForm'
import { CreationSetupReview } from './CreationSetupReview'
import type { SpecTests } from './SpecTestPanel'
import { CreatedAgentDetail, CreatedAgentList } from './CreatedAgents'
import './agent-creation.css'
import type { LibraryCatalogState } from './library-catalog-client'

function problemText(problem: unknown) {
  return problem instanceof Error && problem.name !== 'AbortError'
    ? problem.message
    : 'The request did not finish. Remote work may continue; check the same saved operation before retrying.'
}

export function AgentCreationWorkspace({
  library,
  capability,
  user,
  state,
  view,
  active,
  hasDesigner,
  tests,
  chatBusy,
  canChat,
  requestedTemplate,
  onView,
  onUse,
}: {
  library: LibraryCatalogState
  capability: CreationCapability
  user?: SignedInUser | null
  state: CreatedAgentState
  view: 'create' | 'created'
  active: boolean
  hasDesigner: boolean
  tests?: SpecTests
  chatBusy: boolean
  canChat?: (id: string) => boolean
  requestedTemplate?: {
    id: string
    key: number
    goal?: string
    instructions?: string
  } | null
  onView: (view: 'build' | 'create' | 'created') => void
  onUse: (agent: Agent) => void
}) {
  const templates = library.catalog?.templates ?? []
  const templateError = library.error
  const [templateId, setTemplateId] = useState('')
  const [goal, setGoal] = useState('')
  const [draft, setDraft] = useState<AgentDraft | null>(null)
  const [name, setName] = useState('')
  const [instructions, setInstructions] = useState('')
  const [reviewing, setReviewing] = useState(false)
  // Task instructions accepted while testing a draft, with the template and
  // task they were accepted for. They apply only while both are unchanged.
  const [carried, setCarried] = useState<{
    templateId: string
    goal: string
    instructions: string
  } | null>(null)
  const workspace = useRef<HTMLElement>(null)
  const keyField = useRef<HTMLInputElement>(null)
  const [consent, setConsent] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [pending, setPending] = useState<CreatePayload | null>(null)
  const [selected, setSelected] = useState<CreatedAgent | null>(null)
  const [pollPaused, setPollPaused] = useState(false)
  const [pollAttempt, setPollAttempt] = useState(0)
  const [handledRequest, setHandledRequest] = useState(0)
  const template = templates.find(
    (item) => item.id === (draft?.template_id || templateId),
  )
  const templateModel = template
    ? capability.models?.[template.model_profile.id] || capability.model
    : undefined
  const operationRunning =
    selected?.status === 'creating' || selected?.status === 'deleting'
  const selectedId = selected?.id
  const validSetup =
    !!name.trim() &&
    [...name].length <= 80 &&
    [...instructions.trim()].length >= 10 &&
    [...instructions].length <= 6000
  const readOnlyEntra = isEntraReadOnly(capability)
  const canPublish = canPublishAgent(capability)
  const canManage = canManageAgent(capability)
  const entraAuth = isEntraAuth(capability)
  const draftTests = capability.reason === 'local_preview' ? undefined : tests
  const currentStep = !draft ? 0 : reviewing ? 2 : 1
  const carriedApplies =
    !!carried && carried.templateId === templateId && carried.goal === goal
  const createView: 'build' | 'create' = hasDesigner ? 'build' : 'create'

  useEffect(() => {
    if (!goal && !draft && !pending) return
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault()
      event.returnValue = ''
    }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [goal, draft, pending])

  const { update } = state
  useEffect(() => {
    if (!selectedId || !operationRunning || pollPaused) return
    const abort = new AbortController()
    let timer: number | undefined
    const identifier = selectedId
    async function poll() {
      try {
        const record = parseCreatedAgent(
          await creationRequest(`agents/${identifier}`, {}, abort.signal),
        )
        if (abort.signal.aborted) return
        update(record)
        setSelected(record)
        if (record.status === 'creating' || record.status === 'deleting')
          timer = window.setTimeout(() => void poll(), 3000)
      } catch (problem) {
        if (!abort.signal.aborted) {
          setError(problemText(problem))
          setPollPaused(true)
        }
      }
    }
    void poll()
    return () => {
      abort.abort()
      window.clearTimeout(timer)
    }
  }, [selectedId, operationRunning, pollPaused, pollAttempt, update])

  // A library selection preselects its template unless setup work is already in progress.
  if (requestedTemplate && handledRequest !== requestedTemplate.key) {
    const found = templates.find((item) => item.id === requestedTemplate.id)
    if (found) {
      setHandledRequest(requestedTemplate.key)
      if (!draft && !pending) {
        setTemplateId(found.id)
        setCarried(
          requestedTemplate.goal && requestedTemplate.instructions
            ? {
                templateId: found.id,
                goal: requestedTemplate.goal,
                instructions: requestedTemplate.instructions,
              }
            : null,
        )
        if (requestedTemplate.goal) setGoal(requestedTemplate.goal)
        else if (
          !goal.trim() ||
          templates.some((entry) => entry.example_request === goal)
        )
          setGoal(found.example_request)
        setError('')
      }
    }
  }

  function pickTemplate(item: AgentTemplate) {
    setTemplateId(item.id)
    if (
      !goal.trim() ||
      templates.some((entry) => entry.example_request === goal)
    )
      setGoal(item.example_request)
    setError('')
  }

  async function prepare() {
    if (busy || [...goal.trim()].length < 10 || [...goal].length > 1200) return
    setBusy(true)
    setError('')
    try {
      const prepared = parseDraft(
        await creationRequest('agent-drafts', {
          method: 'POST',
          body: JSON.stringify({
            goal,
            ...(templateId ? { template_id: templateId } : {}),
          }),
        }),
      )
      if (!templates.some((item) => item.id === prepared.template_id))
        throw new Error(
          'The prepared setup does not match an available template.',
        )
      setDraft(prepared)
      setReviewing(false)
      setName(prepared.name)
      setInstructions(
        carried && carriedApplies && prepared.template_id === carried.templateId
          ? carried.instructions
          : prepared.instructions,
      )
      if (carried && !carriedApplies) setCarried(null)
      setConsent(false)
      workspace.current?.scrollTo({ top: 0 })
    } catch (problem) {
      setError(problemText(problem))
    } finally {
      setBusy(false)
    }
  }

  function accept(record: CreatedAgent) {
    update(record)
    setSelected(record)
    setPending(null)
    setDraft(null)
    setCarried(null)
    setGoal('')
    setTemplateId('')
    setConsent(false)
    setPollPaused(false)
    setError('')
    workspace.current?.scrollTo({ top: 0 })
    onView('created')
  }

  async function publish() {
    if (!draft || !canPublish || !consent || !validSetup || busy) return
    const key = operatorKey()
    if (key === null) return
    if (typeof crypto.randomUUID !== 'function') {
      setError(
        'Open the Lab over HTTPS, or a localhost development connection, before creating an agent.',
      )
      return
    }
    const payload = pending || {
      idempotency_key: crypto.randomUUID(),
      template_id: draft.template_id,
      name,
      instructions,
      confirm_cost: true as const,
    }
    setPending(payload)
    setBusy(true)
    setError('')
    try {
      accept(
        parseCreatedAgent(
          await creationRequest('agents', {
            method: 'POST',
            headers: key ? { 'X-Workbench-Creation-Key': key } : {},
            body: JSON.stringify(payload),
          }),
        ),
      )
    } catch (problem) {
      if (
        problem instanceof CreationError &&
        [400, 403, 413].includes(problem.status)
      )
        setPending(null)
      setError(problemText(problem))
    } finally {
      setBusy(false)
    }
  }

  async function checkSubmission() {
    if (!pending || busy) return
    setBusy(true)
    setError('')
    try {
      accept(
        parseCreatedAgent(
          await creationRequest(`agents/created-${pending.idempotency_key}`),
        ),
      )
    } catch (problem) {
      setError(problemText(problem))
    } finally {
      setBusy(false)
    }
  }

  async function refreshSelected() {
    if (!selected || busy) return
    setBusy(true)
    setError('')
    try {
      const record = parseCreatedAgent(
        await creationRequest(`agents/${selected.id}`),
      )
      update(record)
      setSelected(record)
      setPollPaused(false)
      setPollAttempt((value) => value + 1)
    } catch (problem) {
      setError(problemText(problem))
      setPollPaused(true)
    } finally {
      setBusy(false)
    }
  }

  async function operate(action: 'resume' | 'delete') {
    if (!selected || busy || operationRunning) return
    if (action === 'resume' && !canPublish) return
    if (action === 'delete' && !canManage) return
    const key = operatorKey()
    if (key === null) return
    if (
      action === 'delete' &&
      !window.confirm(
        `Delete ${selected.name} from Foundry for everyone in this shared Lab? Export needed chats first. This stops the created runtime; it does not delete other saved chats.`,
      )
    )
      return
    setBusy(true)
    setError('')
    try {
      const record = parseCreatedAgent(
        await creationRequest(
          `agents/${selected.id}${action === 'resume' ? '/resume' : ''}`,
          {
            method: action === 'resume' ? 'POST' : 'DELETE',
            headers: {
              ...(key ? { 'X-Workbench-Creation-Key': key } : {}),
              'If-Match': selected._etag,
            },
          },
        ),
      )
      update(record)
      setSelected(record)
      setPollPaused(false)
    } catch (problem) {
      setError(problemText(problem))
    } finally {
      setBusy(false)
    }
  }

  function operatorKey() {
    if (!capability.requires_operator_key) return ''
    const key = keyField.current?.value || ''
    if (key.length < 32) {
      setError(
        'Enter the operator key (at least 32 characters) to create or delete a real agent. Ask the Lab operator if you do not have it.',
      )
      keyField.current?.focus()
      return null
    }
    return key
  }

  const keyInput = active && (
    <OperatorKeyField
      inputRef={keyField}
      required={capability.requires_operator_key}
      disabled={!canPublish && !canManage}
      capability={capability}
      user={user}
    />
  )

  return (
    <main ref={workspace} className="creation-workspace" hidden={!active}>
      <div className="creation-heading">
        <div>
          <h1>{crumbs[view][1]}</h1>
          {view === 'create' ? (
            !draft && (
              <p>
                Describe the job to prepare a draft. The Lab will match it to a
                template unless you choose one.
              </p>
            )
          ) : (
            <p>
              {canChat
                ? 'Inspect agents published in this Lab. Enable them for Chat under Browse agents.'
                : 'Real Microsoft Foundry agents published in this Lab. Open any ready agent in chat or inspect its setup.'}
            </p>
          )}
        </div>
        {view === 'created' && (
          <div className="creation-actions">
            <button
              className="creation-secondary"
              disabled={state.loading || busy}
              onClick={() => {
                setSelected(null)
                setError('')
                void state.refresh()
              }}
            >
              <RefreshCw size={16} />
              Refresh agents
            </button>
            {!readOnlyEntra && (
              <button
                className="creation-primary"
                onClick={() => {
                  setSelected(null)
                  setError('')
                  onView(createView)
                }}
              >
                <Plus size={16} />
                Create agent
              </button>
            )}
          </div>
        )}
      </div>
      {error && (
        <div className="creation-error creation-error-pinned" role="alert">
          <CircleAlert size={18} />
          <p>{error}</p>
        </div>
      )}
      {(view === 'create' || draft) && (
        <div hidden={view !== 'create'}>
          <ol className="creation-steps" aria-label="Quick start steps">
            {[
              'Describe the job',
              draftTests ? 'Edit and test draft' : 'Review draft',
              ...(canPublish ? ['Review and publish'] : []),
            ].map((label, index) => (
              <li
                key={label}
                aria-current={index === currentStep ? 'step' : undefined}
                data-done={index < currentStep ? 'true' : undefined}
              >
                {label}
              </li>
            ))}
          </ol>
          {readOnlyEntra ? (
            <p className="creation-notice">
              Signed in with Microsoft Entra
              {ownerDetail(user) ? ` as ${ownerDetail(user)}` : ''} (read &amp;
              chat only). You can explore templates and prepare a setup, but
              only allowed Entra creators can publish or delete shared agents.
            </p>
          ) : !canPublish ? (
            <p className="creation-notice">
              {capability.reason === 'local_preview'
                ? 'Local preview: you can prepare and edit a draft. Testing, saving and publishing are unavailable. No model calls are made.'
                : 'Publishing is unavailable for this account or Lab. You can still prepare and edit a draft.'}
            </p>
          ) : null}
          {templateError ? (
            <div className="creation-error" role="alert">
              <p>{templateError}</p>
              <button onClick={library.retry}>Retry templates</button>
            </div>
          ) : !templates.length ? (
            <p role="status">Loading prepared templates...</p>
          ) : null}
          {!draft ? (
            <CreationTaskForm
              templates={templates}
              templateId={templateId}
              goal={goal}
              busy={busy}
              onPick={pickTemplate}
              onTemplateId={setTemplateId}
              onGoal={setGoal}
              onPrepare={() => void prepare()}
              carryNote={
                !carried
                  ? undefined
                  : carriedApplies
                    ? 'The task instructions you accepted while testing will be used. You can switch back to the template\u2019s text on the next step.'
                    : 'The instructions you accepted while testing no longer apply, because the task or template changed. The template\u2019s prepared text will be used.'
              }
            />
          ) : (
            <CreationSetupReview
              draft={draft}
              template={template}
              templateModel={templateModel}
              name={name}
              instructions={instructions}
              acceptedInstructions={
                carried && carriedApplies ? carried.instructions : undefined
              }
              consent={consent}
              pending={pending}
              busy={busy}
              publishEnabled={canPublish}
              tests={draftTests}
              reviewing={reviewing}
              onReview={(open) => {
                setReviewing(open)
                setConsent(false)
              }}
              onAccept={(next) => {
                setInstructions(next)
                setTemplateId(draft.template_id)
                setCarried({
                  templateId: draft.template_id,
                  goal,
                  instructions: next,
                })
                setConsent(false)
              }}
              publishMinutes={Math.ceil(
                capability.publication_timeout_seconds / 60,
              )}
              validSetup={validSetup}
              operatorKey={view === 'create' && keyInput}
              onChangeTask={() => {
                setDraft(null)
                setError('')
                setConsent(false)
              }}
              onName={(value) => {
                setName(value)
                setConsent(false)
              }}
              onInstructions={(value) => {
                setInstructions(value)
                setConsent(false)
              }}
              onConsent={setConsent}
              onPublish={() => void publish()}
              onCheck={() => void checkSubmission()}
            />
          )}
        </div>
      )}
      {view === 'created' && (
        <>
          {state.error && (
            <p className="creation-error" role="alert">
              {state.error}
            </p>
          )}
          {!capability.storage_enabled ? (
            <p className="creation-notice">
              Created-agent storage is not connected. No saved created agents
              can be listed here.
            </p>
          ) : selected ? (
            <CreatedAgentDetail
              record={selected}
              templates={templates}
              busy={busy}
              chatBusy={chatBusy}
              chatEnabled={canChat?.(selected.id)}
              operationRunning={operationRunning}
              pollPaused={pollPaused}
              publishEnabled={canPublish}
              canManage={canManage}
              readOnly={readOnlyEntra}
              entraAuth={entraAuth}
              operatorKey={keyInput}
              onBack={() => {
                setSelected(null)
                setError('')
              }}
              onRefresh={() => void refreshSelected()}
              onUse={onUse}
              onOperate={(action) => void operate(action)}
            />
          ) : state.loading ? (
            <p role="status">Loading saved agents...</p>
          ) : (
            <CreatedAgentList
              records={state.records}
              error={state.error}
              canCreate={!readOnlyEntra}
              onSelect={(record) => {
                setSelected(record)
                setError('')
                setPollPaused(false)
              }}
              onCreate={() => onView(createView)}
            />
          )}
        </>
      )}
    </main>
  )
}
