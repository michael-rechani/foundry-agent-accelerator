import { useRef, useState, type DragEvent, type RefObject } from 'react'
import { Bot, Cpu, FlaskConical, Layers, Upload, X } from 'lucide-react'
import { isDesignerId } from './agent-designer'
import {
  parseAgentSpec,
  stripStreamingSpec,
  type AgentSpec,
} from './agent-spec'
import { AgentCanvasPane, type BlueprintRevision } from './AgentCanvasPane'
import type { AutoRouteAgent } from './auto-route'
import { diffSpecs } from './spec-diff'
import { ChatComposer } from './ChatComposer'
import {
  ChatError,
  TraceInspectProvider,
  type TraceAvailability,
  type TraceInspectHandler,
} from './ChatError'
import { ChatMessages } from './ChatMessages'
import { ChatLandingActions } from './ChatLandingActions'
import { ChatModelRouting } from './ChatModelRouting'
import { ChatStarters, ChatWelcome } from './ChatWelcome'
import type { SpecBuild } from './SpecBuildPanel'
import type { SpecTests } from './SpecTestPanel'
import type { chatLimits } from './chat-helpers'
import { withRating } from './answer-feedback'
import type { DemoScenario } from './demo-scenarios'
import { composePromptWithAttachment } from './file-attachments'
import { isModelRouterDeployment } from './model-prices'
import type { Conversation } from './use-conversation'
import type { Agent, Config } from './workspace-config'

const REMIX_STARTERS = [
  {
    label: 'Tighten guardrails',
    text: 'Tighten the guardrails and handoff rules in this blueprint so ambiguous or out-of-scope requests always escalate to a human reviewer.',
  },
  {
    label: 'Check missing info',
    text: 'Update the instructions so the agent checks for missing required inputs first and asks concise clarifying questions before drafting an answer.',
  },
  {
    label: 'Simplify instructions',
    text: 'Rewrite the instructions to be shorter, clearer, and easier to audit while keeping the same core job and boundaries.',
  },
] as const

// The chat page: vertically centered studio canvas when empty, transitioning
// smoothly to a scrolling conversation with a bottom-docked composer once active.
// When the Agent designer produces or imports a blueprint, a live split-pane
// canvas docks alongside the conversation with revision history and diffs.
export function ChatConversation({
  active,
  config,
  agent,
  conversation,
  design,
  historyBusy,
  isPreview,
  benchmarkModels = [],
  defaultModel = null,
  selectedModel = null,
  onSelectModel,
  presenting,
  clean,
  agentLabels,
  agentNotice,
  availabilityNotice,
  previewNotice,
  importError = '',
  onDismissImportError,
  onImportFile,
  onConnectFoundry,
  onClearImport,
  welcomeInProgress,
  startupFailed = false,
  limits,
  editor,
  bottom,
  latestAnswer,
  onFreshDemo,
  onCopy,
  onPrompt,
  onSubmit,
  onTryAgain,
  onStop,
  onContinue,
  onOpenRates,
  templates,
  onCreateFromTemplate,
  landing = false,
  onOpenLibrary,
  autoRoute,
  onDesign,
  onInspectTrace,
  canInspectTrace,
  onEvaluate,
  build,
  tests,
}: {
  active: boolean
  config: Config | null
  agent?: Agent
  conversation: Conversation
  design: Conversation
  historyBusy: boolean
  isPreview: boolean
  benchmarkModels?: string[]
  defaultModel?: string | null
  selectedModel?: string | null
  onSelectModel?: (model: string) => void
  presenting: boolean
  clean: boolean
  agentLabels: Record<string, string>
  agentNotice: string
  availabilityNotice?: string
  previewNotice: string
  importError?: string
  onDismissImportError?: () => void
  onImportFile?: (file: File) => void
  onConnectFoundry?: () => void
  onClearImport?: () => void
  welcomeInProgress: boolean
  startupFailed?: boolean
  limits: ReturnType<typeof chatLimits>
  editor: RefObject<HTMLTextAreaElement | null>
  bottom: RefObject<HTMLDivElement | null>
  latestAnswer: RefObject<HTMLElement | null>
  onFreshDemo: (scenario: DemoScenario) => void
  onCopy: (text: string, done?: string) => void
  onPrompt: (text: string) => void
  onSubmit: () => void
  onTryAgain: () => void
  onStop: () => void
  onContinue: () => void
  onOpenRates?: () => void
  templates?: { id: string; label: string }[]
  onCreateFromTemplate?: (
    templateId: string,
    goal?: string,
    instructions?: string,
  ) => void
  // The default start screen offers only the actions enabled in this Lab.
  landing?: boolean
  onOpenLibrary?: () => void
  autoRoute?: AutoRouteAgent
  onDesign?: () => void
  onInspectTrace?: TraceInspectHandler
  canInspectTrace?: TraceAvailability
  onEvaluate?: () => void
  build?: SpecBuild
  tests?: SpecTests
}) {
  const {
    draft,
    seed,
    turns,
    pending,
    streaming,
    turnStartedAt,
    busy,
    error,
    saved,
    dirty,
    activeDemo,
    importedBlueprint,
    attachment,
    recorded,
    setDraft,
    setTurns,
    setDirty,
    setPending,
    setError,
    setActiveDemo,
    setAttachment,
    prefill,
  } = conversation
  const { selected } = conversation

  // Per-revision voice-authored spec edits and accepted test-loop instructions.
  const [editedSpecs, setEditedSpecs] = useState<Record<string, AgentSpec>>({})
  const [revisedInstructions, setRevisedInstructions] = useState<
    Record<string, string | null>
  >({})
  const [canvasOpen, setCanvasOpen] = useState(false)
  const [selectedRevisionId, setSelectedRevisionId] = useState<string | null>(
    null,
  )
  const [dragging, setDragging] = useState(false)
  const dragDepthRef = useRef(0)

  const plain = !!agent && isDesignerId(agent.id)
  const draftingSpec =
    design.busy &&
    !!design.streaming &&
    stripStreamingSpec(design.streaming.text).draftingSpec

  // Build ordered blueprint revision history: optional Imported baseline + v1, v2, ...
  const revisions: BlueprintRevision[] = []
  const blueprintByTurn = new Map<
    number,
    { id: string; label: string; name: string }
  >()

  if (design.importedBlueprint) {
    const imported = design.importedBlueprint
    const revisionKey = `imported:${imported.importedAt}`
    revisions.push({
      id: 'imported',
      revisionKey,
      label: 'Imported',
      spec: imported.spec,
      sourceFileName: imported.sourceFileName,
      format: imported.format,
      runtime: imported.runtime,
      bundleFiles: imported.bundleFiles,
    })
  }

  if (design.turns.length) {
    let version = 0
    design.turns.forEach((turn, index) => {
      const parsed = parseAgentSpec(turn.result.text).spec
      if (!parsed) return
      const previous = revisions[revisions.length - 1]
      if (previous && !diffSpecs(previous.spec, parsed).hasChanges) {
        const effectiveName = (
          editedSpecs[previous.revisionKey] ?? previous.spec
        ).name
        blueprintByTurn.set(index, {
          id: previous.id,
          label: previous.label,
          name: effectiveName,
        })
        return
      }
      version += 1
      const id = `v${version}`
      const revisionKey = `turn:${index}:${turn.result.request_id}`
      const effectiveName = (editedSpecs[revisionKey] ?? parsed).name
      revisions.push({
        id,
        revisionKey,
        label: id,
        spec: parsed,
        turnIndex: index,
      })
      blueprintByTurn.set(index, { id, label: id, name: effectiveName })
    })
  }

  const revisionSignature = revisions
    .map((item) => `${item.id}:${item.revisionKey}`)
    .join('|')

  // Import and history restore can mount a new thread with revisions already present.
  const [prevSignature, setPrevSignature] = useState('')
  if (revisionSignature !== prevSignature) {
    setPrevSignature(revisionSignature)
    if (revisions.length > 0) {
      setSelectedRevisionId(revisions[revisions.length - 1].id)
      setCanvasOpen(true)
    } else {
      setSelectedRevisionId(null)
      setCanvasOpen(false)
    }
  }

  const [prevDrafting, setPrevDrafting] = useState(draftingSpec)
  if (draftingSpec !== prevDrafting) {
    setPrevDrafting(draftingSpec)
    if (draftingSpec) setCanvasOpen(true)
  }

  const hasDraft = revisions.length > 0 || draftingSpec
  const hasBlueprintSurface = plain && hasDraft
  const activeRevision =
    revisions.find((item) => item.id === selectedRevisionId) ??
    revisions[revisions.length - 1]
  const showCanvas = hasBlueprintSurface && canvasOpen

  const draftMode = !draft.trim()
    ? 'empty'
    : draft === seed
      ? 'example'
      : 'typed'
  const isEmpty =
    !turns.length && !pending && !streaming && !activeDemo && !recorded
  const showLanding =
    landing && !plain && !importedBlueprint && !!agent && !!onOpenLibrary
  const importedTemplate = importedBlueprint?.spec.closest_template
  const testAction =
    !tests || !importedBlueprint
      ? undefined
      : importedTemplate === null
        ? 'Try a message'
        : templates?.some((item) => item.id === importedTemplate)
          ? 'Test draft'
          : undefined
  const onRetry =
    agent &&
    (draft.trim() || attachment) &&
    !busy &&
    !historyBusy &&
    !limits.limitReasons.length
      ? onSubmit
      : undefined
  const onDismissError = () => {
    setError(null)
    setPending('')
  }
  const lastObserved = [...turns]
    .reverse()
    .find((turn) => turn.result.model_observation)
  const headerModel =
    selectedModel ??
    defaultModel ??
    lastObserved?.result.model_observation?.deployment ??
    null

  function hasFileTransfer(event: DragEvent) {
    return Array.from(event.dataTransfer?.types ?? []).includes('Files')
  }

  function handleDragEnter(event: DragEvent) {
    if (!onImportFile || busy || historyBusy || !hasFileTransfer(event)) return
    event.preventDefault()
    dragDepthRef.current += 1
    setDragging(true)
  }

  function handleDragOver(event: DragEvent) {
    if (!onImportFile || busy || historyBusy || !hasFileTransfer(event)) return
    event.preventDefault()
    event.dataTransfer.dropEffect = 'copy'
  }

  function handleDragLeave(event: DragEvent) {
    if (!dragging) return
    event.preventDefault()
    dragDepthRef.current = Math.max(0, dragDepthRef.current - 1)
    if (dragDepthRef.current === 0) setDragging(false)
  }

  function handleDrop(event: DragEvent) {
    if (!onImportFile || busy || historyBusy) return
    if (!hasFileTransfer(event)) return
    dragDepthRef.current = 0
    setDragging(false)
    if (event.defaultPrevented) return
    event.preventDefault()
    const file = event.dataTransfer.files?.[0]
    if (file) onImportFile(file)
  }

  const composer = (
    <ChatComposer
      key={conversation.thread}
      editor={editor}
      clean={clean}
      centered={isEmpty}
      agent={agent}
      config={config}
      draft={draft}
      attachment={attachment}
      busy={busy}
      historyBusy={historyBusy}
      turns={turns}
      turnCount={turns.length}
      characters={limits.characters}
      requestBytes={limits.requestBytes}
      contextUsage={limits.contextUsage}
      limitReasons={limits.limitReasons}
      saved={!!saved}
      dirty={dirty}
      isPreview={isPreview}
      benchmarkModels={benchmarkModels}
      defaultModel={defaultModel}
      selectedModel={selectedModel}
      remixName={importedBlueprint?.spec.name}
      onImportFile={plain || autoRoute ? onImportFile : undefined}
      onAttach={(document) => {
        if (document) conversation.pinSelection()
        setAttachment(document)
      }}
      onSelectModel={onSelectModel}
      onDraft={(value) => {
        if (value) conversation.pinSelection()
        setDraft(value)
        if (!busy) setPending('')
      }}
      onSubmit={onSubmit}
      onCopyPrompt={() =>
        onCopy(composePromptWithAttachment(draft, attachment), 'Prompt copied.')
      }
      onStop={onStop}
      onContinue={onContinue}
      onOpenRates={onOpenRates}
    />
  )

  // A chosen prompt lands in the box ready to edit: focused, selected, and the
  // start screen kept at its top so the title stays in view.
  const editPrompt = (text: string, load: (text: string) => void) => {
    load(text)
    const stage = editor.current?.closest('main')
    requestAnimationFrame(() => {
      const box = editor.current
      if (!box) return
      box.focus({ preventScroll: true })
      box.select()
      stage?.scrollTo({ top: 0 })
    })
  }

  function editFollowUp(text: string) {
    const prefix =
      draft.trim() && draft !== seed ? `${draft.trimEnd()}\n\n` : ''
    if (prefix) setDraft(prefix + text)
    else prefill(text)
    const box = editor.current
    requestAnimationFrame(() => {
      box?.focus()
      box?.setSelectionRange(prefix.length, prefix.length + text.length)
    })
  }

  const offerImport =
    isEmpty && availabilityNotice && (onImportFile || onConnectFoundry)
  const actions = (showLanding || offerImport) && (
    <ChatLandingActions
      key={`actions-${conversation.thread}`}
      disabled={busy || historyBusy}
      onOpenLibrary={showLanding ? onOpenLibrary : undefined}
      autoRoute={autoRoute}
      onPrompt={editFollowUp}
      onDesign={showLanding ? onDesign : undefined}
      resumeDesign={
        !!(
          design.draft ||
          design.attachment ||
          design.turns.length ||
          design.importedBlueprint
        )
      }
      onImportFile={onImportFile}
      onConnectFoundry={onConnectFoundry}
    />
  )

  const unavailable = availabilityNotice && (
    <div className={isEmpty ? 'chat-welcome simple' : 'chat-strip'}>
      {isEmpty && (
        <h1>
          {config?.agent_availability?.storage_available && !selected
            ? 'No agents enabled for Chat'
            : 'Agent unavailable'}
        </h1>
      )}
      <p className={isEmpty ? 'welcome-subtitle' : undefined} role="status">
        {availabilityNotice}
      </p>
      <button type="button" className="inline-link" onClick={onOpenLibrary}>
        Browse agents
      </button>
    </div>
  )

  return (
    <div
      className={`conversation-layout${showCanvas ? ' has-canvas' : ''}${dragging ? ' is-dragging-file' : ''}`}
      hidden={!active}
      onDragEnter={handleDragEnter}
      onDragOver={handleDragOver}
      onDragLeave={handleDragLeave}
      onDrop={handleDrop}
    >
      {dragging && onImportFile && (
        <div className="chat-drop-overlay" aria-live="polite">
          <div className="chat-drop-card">
            <Upload size={22} aria-hidden="true" />
            <strong>Drop an agent to open it as a draft</strong>
            <span>
              Supports <code>.agent-bundle.zip</code> and{' '}
              <code>.foundry-agent.json</code> exports
            </span>
          </div>
        </div>
      )}
      <main
        className={isEmpty ? 'conversation-view is-empty' : 'conversation-view'}
      >
        {agent && !plain && (headerModel || onEvaluate) && (
          <div className="chat-strip" role="group" aria-label="Chat agent">
            {!isEmpty && (
              <>
                <span className="chat-strip-icon" aria-hidden="true">
                  <Bot size={15} />
                </span>
                <strong className="chat-strip-name">{agent.label}</strong>
              </>
            )}
            {headerModel && isModelRouterDeployment(headerModel) ? (
              <ChatModelRouting deployment={headerModel} turns={turns} />
            ) : headerModel ? (
              <span className="chat-strip-model" title="Model">
                <Cpu size={12} aria-hidden="true" />
                {headerModel}
              </span>
            ) : null}
            {onEvaluate && (
              <button
                type="button"
                className="chat-strip-evaluate"
                title="Run tests on this agent and see its quality, speed and cost"
                aria-label={`Evaluate ${agent.label}`}
                onClick={onEvaluate}
              >
                <FlaskConical size={14} aria-hidden="true" />
                <span>Evaluate this agent</span>
              </button>
            )}
          </div>
        )}
        {!isEmpty && unavailable}
        {agentNotice && !availabilityNotice && (
          <p className="creation-error" role="alert">
            {agentNotice}
          </p>
        )}
        {previewNotice && (
          <p className="creation-error" role="alert">
            {previewNotice}
          </p>
        )}
        {importError && (
          <div className="creation-error import-error-banner" role="alert">
            <span>{importError}</span>
            {onDismissImportError && (
              <button
                type="button"
                className="import-error-dismiss"
                aria-label="Dismiss import error"
                onClick={onDismissImportError}
              >
                <X size={14} aria-hidden="true" />
              </button>
            )}
          </div>
        )}
        {hasBlueprintSurface && !canvasOpen && (
          <div className="canvas-reopen-bar">
            <button
              type="button"
              className="canvas-reopen-button"
              onClick={() => setCanvasOpen(true)}
            >
              <Layers size={14} aria-hidden="true" />
              <span>
                Open Live Canvas
                {activeRevision
                  ? ` · ${activeRevision.spec.name} (${activeRevision.label})`
                  : ''}
              </span>
            </button>
          </div>
        )}
        {isEmpty ? (
          <div className="empty-chat-stage">
            {unavailable || (
              <ChatWelcome
                agent={agent}
                localPreview={config?.mode === 'preview'}
                isPreview={isPreview}
                inProgress={welcomeInProgress}
                landing={showLanding}
                importedBlueprint={importedBlueprint}
                testAction={testAction}
                startupFailed={startupFailed}
              />
            )}
            {(!availabilityNotice || !!draft || !!attachment || busy) &&
              composer}
            {actions}
            <ChatStarters
              key={selected}
              agent={agent}
              config={config}
              draftMode={draftMode}
              imported={!!importedBlueprint}
              onPrompt={(text) => editPrompt(text, onPrompt)}
            />
            {importedBlueprint && !busy && !historyBusy && (
              <div
                className="remix-starters"
                role="group"
                aria-label="Quick remix ideas"
              >
                {REMIX_STARTERS.map((item) => (
                  <button
                    key={item.label}
                    type="button"
                    className="remix-starter-chip"
                    onClick={() => editPrompt(item.text, onPrompt)}
                  >
                    {item.label}
                  </button>
                ))}
              </div>
            )}
            {error && (
              <ChatError
                key={error.details}
                failure={error}
                onRetry={onRetry}
                onDismiss={onDismissError}
                onCopy={onCopy}
                onInspectTrace={onInspectTrace}
              />
            )}
          </div>
        ) : (
          <>
            <TraceInspectProvider
              value={onInspectTrace}
              available={canInspectTrace}
            >
              <ChatMessages
                key={`messages-${conversation.thread}`}
                config={config}
                agent={agent}
                agentLabels={agentLabels}
                isPreview={isPreview}
                inProgress={welcomeInProgress}
                presenting={presenting}
                busy={busy}
                historyBusy={historyBusy}
                turns={turns}
                pending={pending}
                streaming={streaming}
                turnStartedAt={turnStartedAt}
                error={error}
                activeDemo={activeDemo}
                recorded={recorded}
                isDemoInput={draft.trim() === activeDemo?.input.trim()}
                bottom={bottom}
                latestAnswer={latestAnswer}
                onFreshDemo={onFreshDemo}
                onCloseDemo={() => setActiveDemo(null)}
                onDemoStep={(prompt) => {
                  prefill(prompt)
                  editor.current?.focus()
                }}
                onCopy={onCopy}
                onRate={(index, rating) => {
                  setTurns((previous) => withRating(previous, index, rating))
                  setDirty(true)
                }}
                onTryAgain={agent && !isPreview ? onTryAgain : undefined}
                onFollowUp={agent ? editFollowUp : undefined}
                clarifyActions={autoRoute && actions}
                templates={templates}
                onCreateFromTemplate={onCreateFromTemplate}
                build={build}
                tests={tests}
                blueprintByTurn={plain ? blueprintByTurn : undefined}
                activeBlueprintId={activeRevision?.id}
                canvasOpen={canvasOpen}
                onSelectBlueprint={(id) => {
                  setSelectedRevisionId(id)
                  setCanvasOpen(true)
                }}
                onRetry={onRetry}
                onDismissError={onDismissError}
              />
            </TraceInspectProvider>
            {composer}
          </>
        )}
      </main>
      {hasDraft && (
        <div className="design-pane-slot" hidden={!showCanvas}>
          <AgentCanvasPane
            active={active && showCanvas}
            revisions={revisions}
            activeId={activeRevision?.id ?? ''}
            importedBlueprint={design.importedBlueprint}
            draftingSpec={draftingSpec}
            turnsCount={design.turns.length}
            busy={design.busy || historyBusy}
            templates={templates}
            editedSpecs={editedSpecs}
            revisedInstructions={revisedInstructions}
            onSelectRevision={(id) => setSelectedRevisionId(id)}
            onClose={() => setCanvasOpen(false)}
            onApplySpec={(revisionKey, next) => {
              const current =
                editedSpecs[revisionKey] ??
                revisions.find((item) => item.revisionKey === revisionKey)?.spec
              if (current && next.instructions !== current.instructions) {
                setRevisedInstructions((previous) => ({
                  ...previous,
                  [revisionKey]: null,
                }))
              }
              setEditedSpecs((previous) => ({
                ...previous,
                [revisionKey]: next,
              }))
            }}
            onAcceptInstructions={(revisionKey, instructions) => {
              setRevisedInstructions((previous) => ({
                ...previous,
                [revisionKey]: instructions,
              }))
            }}
            onCreateFromTemplate={onCreateFromTemplate}
            build={build}
            tests={tests}
            onClearImport={
              design.turns.length === 0 && design.importedBlueprint
                ? onClearImport
                : undefined
            }
          />
        </div>
      )}
    </div>
  )
}
