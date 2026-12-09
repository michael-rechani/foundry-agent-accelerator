import { useEffect, useEffectEvent, useState } from 'react'
import './chat.css'
import {
  resolveBenchmarkModels,
  resolveSelectedModel,
  selectedModelOverride,
} from './benchmark-models'
import { useWorkspaceConfig, type Agent } from './workspace-config'
import { canPublishAgent, isEntraReadOnly } from './entra-access'
import { ConfirmDialog } from './ConfirmDialog'
import { ContinueDialog } from './ContinueDialog'
import { ReviewWorkspace } from './ReviewWorkspace'
import { AgentCreationWorkspace } from './AgentCreationWorkspace'
import { useCreatedAgents } from './agent-creation-client'
import { ChatSidebar, type View } from './ChatSidebar'
import { libraryViews } from './navigation'
import { LibraryTabs } from './LibraryTabs'
import { ChatTopbar } from './ChatTopbar'
import { ChatConfigStatus } from './ChatConfigStatus'
import { buildAutoRouteAgent } from './auto-route'
import { ChatConversation } from './ChatConversation'
import { ChatToast } from './ChatToast'
import { HistoryView, type SavedChat } from './HistoryView'
import { AgentCatalog } from './AgentCatalog'
import { PerformanceView } from './PerformanceView'
import type { Measurement } from './performance-stats'
import { RequestLog } from './RequestLog'
import { OperationsView } from './OperationsView'
import { ArchitectureFlowView } from './architecture/ArchitectureFlowView'
import { VoiceLiveWorkspace } from './voice/VoiceLiveWorkspace'
import { AgentLibrary, type ReadyAgent } from './AgentLibrary'
import { ExploreDemos } from './ExploreDemos'
import { AddOns } from './AddOns'
import { JobFinder } from './JobFinder'
import { LabGuide } from './LabGuide'
import {
  isPreviewId,
  previewTemplateId,
  type LibraryTemplate,
} from './library-catalog'
import { isDesignerId } from './agent-designer'
import { parseAgentSpec } from './agent-spec'
import { parseBlueprintFile } from './bundle-import'
import {
  agentForDemo,
  demoForSample,
  type DemoScenario,
} from './demo-scenarios'
import { hoodViews, loadUnderTheHood, saveUnderTheHood } from './under-the-hood'
import { chatLimits, exportConversation } from './chat-helpers'
import { clearDemoChecks, exportDemoChecks } from './demo-checks'
import { useChatHistory } from './use-chat-history'
import { useChatSubmit } from './use-chat-submit'
import { useChatView } from './use-chat-view'
import {
  useAutoGrowEditor,
  useConversationScroll,
  useUnsavedWarning,
} from './use-chat-effects'
import { useConversation } from './use-conversation'
import { useDependencyHealth } from './use-dependency-health'
import { useLibraryPreviews } from './use-library-previews'
import { ProjectWorkspace } from './ProjectWorkspace'
import { useProjectBriefs } from './use-project-briefs'
import { projectDesignerPrompt, type ProjectBrief } from './project-brief'

// A change that would clear the chat on screen, held until the person agrees.
type PendingChange = {
  title: string
  message: string
  confirmLabel: string
  run: () => void
}

export default function ChatWorkspace() {
  const {
    config,
    error: configError,
    retry: retryConfig,
  } = useWorkspaceConfig()
  const { view, setView } = useChatView(config)
  const {
    library,
    previewCapability,
    previewList,
    designer,
    previewFor,
    previewsLoading,
    previewNote,
    previewOptions,
  } = useLibraryPreviews(config, view)
  // Chat opens on the clean free-form Agent Factory canvas whenever the
  // designer is available, and only switches to a specific agent when chosen.
  const conversation = useConversation(
    designer ? designer.id : config?.default_agent,
  )
  const { selected, draft, seed, turns, busy, dirty, activeDemo } = conversation
  const createdAgents = useCreatedAgents(config?.agent_creation)
  const availableAgents: Agent[] = [
    ...(config?.agents || []),
    ...createdAgents.records
      .map((record) => record.agent)
      .filter((item): item is Agent => item !== null),
  ]
  const [notice, setNotice] = useState('')
  const [importError, setImportError] = useState('')
  const [query, setQuery] = useState('')
  const [measurements, setMeasurements] = useState<Measurement[]>([])
  const [modelChoice, setModelChoice] = useState<{
    key: string
    model: string
  } | null>(null)
  const [continuing, setContinuing] = useState(false)
  const [changing, setChanging] = useState<PendingChange | null>(null)
  const [presenting, setPresenting] = useState(false)
  const projects = useProjectBriefs()
  const [chatProjectId, setChatProjectId] = useState<string | null>(null)
  const chatProject = projects.projects.find(
    (item) => item.id === chatProjectId,
  )
  const [hood, setHood] = useState(loadUnderTheHood)
  const [mobileNavOpen, setMobileNavOpen] = useState(false)
  const [libraryDetail, setLibraryDetail] = useState('')
  const [requestedTemplate, setRequestedTemplate] = useState<{
    id: string
    key: number
    goal?: string
    instructions?: string
  } | null>(null)
  const { dependencyHealth, loadDependencyHealth } = useDependencyHealth(view)
  const {
    historyBusy,
    savedChats,
    historyLoaded,
    cursor,
    listHistory,
    saveChat,
    openChat,
    deleteChat,
  } = useChatHistory({
    config,
    conversation,
    availableAgents,
    createdAgents,
    setView,
    setNotice,
  })
  const loadLinkedHistory = useEffectEvent(() => {
    if (!historyLoaded && !historyBusy) void listHistory()
  })
  useEffect(() => {
    if (view === 'history' && config?.history_enabled) loadLinkedHistory()
  }, [view, config?.history_enabled])
  const isPreview = isPreviewId(selected)
  const designing = isDesignerId(selected)
  const autoRouteAgent = buildAutoRouteAgent(config)
  const previewTemplate = designing ? undefined : previewTemplateId(selected)
  const agent = designing
    ? designer
    : autoRouteAgent && selected === autoRouteAgent.id
      ? autoRouteAgent
      : (isPreview ? previewList : availableAgents).find(
          (item) => item.id === selected,
        )
  const agentLabels = Object.fromEntries(
    availableAgents.map((item) => [item.agent, item.label]),
  )
  const autoRouteOption = autoRouteAgent
    ? {
        agent: autoRouteAgent,
        detail: [
          autoRouteAgent.category,
          ...(config?.auto_route?.targets ?? []).map(
            (targetId) =>
              availableAgents.find((item) => item.id === targetId)?.label ??
              targetId,
          ),
        ].join(' '),
      }
    : undefined
  const readyOptions = availableAgents.map((item) => ({
    agent: item,
    detail: item.category,
  }))
  const benchmark = resolveBenchmarkModels(previewCapability)
  const benchmarkKey = benchmark.models.join('\0')
  const selectedModel = resolveSelectedModel(
    modelChoice?.key === benchmarkKey ? modelChoice.model : null,
    benchmark,
  )
  const modelOverride = selectedModelOverride({
    isPreview,
    selectedModel,
    options: benchmark,
  })
  const limits = chatLimits({
    config,
    turns,
    draft,
    selected,
    thread: conversation.thread,
    model: modelOverride,
    importedBlueprint: conversation.importedBlueprint,
  })
  const specWork =
    designing && turns.some((turn) => parseAgentSpec(turn.result.text).spec)
  const unsaved = dirty || !!draft || busy || specWork
  const libraryCount = library.catalog?.templates.length
  // Keep the top bar minimal during the general Agent Designer conversation
  // until a specific agent is chosen; once a reply exists, Save & Export appear.
  const clean = view === 'chat' && designing
  const ownerScopedHistory = config?.history_scope === 'owner'
  const saveDisabled =
    (isPreview && !designing) ||
    !config?.history_enabled ||
    !turns.length ||
    busy ||
    historyBusy ||
    !dirty
  const saveNote =
    isPreview && !designing
      ? "Preview chats can't be saved."
      : !config?.history_enabled
        ? ownerScopedHistory
          ? 'Saved history isn\u2019t enabled in this Lab. Use Export conversation to keep a local copy.'
          : 'Shared history isn\u2019t enabled in this Lab. Use Export conversation to keep a local copy.'
        : undefined
  const readOnlyEntra = isEntraReadOnly(config?.agent_creation)
  const canCreate = canPublishAgent(config?.agent_creation)
  const createThis =
    agent && previewTemplate && config?.agent_creation && !readOnlyEntra
      ? () => createFromTemplate(previewTemplate)
      : undefined

  useUnsavedWarning(unsaved)
  const { bottom, latestAnswer } = useConversationScroll(
    view,
    busy,
    turns,
    activeDemo,
    conversation.streaming?.text,
  )
  const editor = useAutoGrowEditor(draft, view)
  const [switcherOpen, setSwitcherOpen] = useState(false)
  const { submit, ask, retry, stop } = useChatSubmit({
    config,
    agent,
    conversation,
    historyBusy,
    exceedsLimit: limits.exceedsLimit,
    payload: limits.payload,
    model: modelOverride,
    editor,
    setNotice,
    onMeasure: (measurement) =>
      setMeasurements((previous) => [...previous, measurement]),
  })

  function agentLabel(id: string) {
    return [
      ...(designer ? [designer] : []),
      ...(autoRouteAgent ? [autoRouteAgent] : []),
      ...availableAgents,
      ...previewList,
    ].find((item) => item.id === id)?.label
  }

  // Asks before clearing messages the person wrote. An example the app put in
  // the message box, and left untouched, isn't theirs to lose.
  function confirmClear(
    title: string,
    confirmLabel: string,
    lead: string,
    run: () => void,
    sourceAgent?: string,
  ) {
    const draftEdited = draft.trim() !== '' && draft !== seed
    if (!dirty && !draftEdited && !specWork) {
      run()
      return
    }
    const lost = !dirty
      ? 'draft'
      : draftEdited
        ? 'conversation and draft'
        : 'conversation'
    const clearedLine =
      dirty || draftEdited
        ? sourceAgent
          ? `Your unsaved ${lost} with ${sourceAgent} will be cleared.`
          : `Your unsaved ${lost} will be cleared.`
        : ''
    setChanging({
      title,
      confirmLabel,
      message: [
        lead,
        clearedLine,
        specWork
          ? 'Spec-card tests, accepted instructions, and publication details will be cleared. Remote work may continue and incur charges.'
          : '',
        "Saved history isn't deleted.",
      ]
        .filter(Boolean)
        .join(' '),
      run,
    })
  }

  function newChat(
    agentId = selected,
    focusEditor = false,
    projectId: string | null = null,
    fromNewChatButton = false,
  ) {
    if (busy || historyBusy) return
    const start = () => {
      resetConversation(agentId)
      setChatProjectId(projectId)
      // The sidebar button can be pressed from any view, so land in the box.
      if (focusEditor) setTimeout(() => editor.current?.focus(), 0)
    }
    if (fromNewChatButton || agentId === selected)
      confirmClear(
        'Start a new chat?',
        'Start new chat',
        '',
        start,
        fromNewChatButton && agentId !== selected
          ? agentLabel(selected)
          : undefined,
      )
    else
      confirmClear(
        `Switch to ${agentLabel(agentId) || 'this agent'}?`,
        'Switch agent',
        'Switching agents starts a new chat.',
        start,
      )
  }

  function resetConversation(agentId: string, initialDraft = '') {
    setChatProjectId(null)
    conversation.reset(agentId, initialDraft)
    setNotice('')
    setImportError('')
    setView('chat')
  }

  async function importBlueprintFile(file: File) {
    if (busy || historyBusy || !designer) return
    setImportError('')
    try {
      const imported = await parseBlueprintFile(file)
      const load = () => {
        resetConversation(designer.id)
        conversation.setImportedBlueprint(imported)
        setNotice(`Imported "${imported.spec.name}" ready to remix.`)
        setTimeout(() => editor.current?.focus(), 0)
      }
      confirmClear(
        `Import "${imported.spec.name}" into a new chat?`,
        'Import blueprint',
        'Importing opens a new remix chat with this blueprint loaded in the Live Agent Canvas.',
        load,
      )
    } catch (caught) {
      const message =
        caught instanceof Error ? caught.message : 'Could not import that file.'
      setImportError(message)
      setView('chat')
    }
  }

  function exportChat() {
    exportConversation(
      agent,
      turns,
      draft,
      activeDemo ? exportDemoChecks(activeDemo) : undefined,
    )
  }

  function templateIdFor(agentId: string) {
    return (
      previewTemplateId(agentId) ??
      createdAgents.records.find((record) => record.id === agentId)
        ?.template_id ??
      agentId
    )
  }

  function loadPrompt(text: string) {
    conversation.prefill(text)
    const isTemplateChat =
      !!previewTemplateId(selected) ||
      createdAgents.records.some((record) => record.id === selected)
    const demo =
      !turns.length && isTemplateChat
        ? demoForSample(templateIdFor(selected), text)
        : undefined
    conversation.setActiveDemo(demo ?? null)
    if (demo) clearDemoChecks(demo.id)
  }

  function loadDemo(scenario: DemoScenario) {
    if (!config || busy || historyBusy) return
    const target = agentForDemo(
      scenario,
      availableAgents,
      createdAgents.records,
      previewFor,
    )
    if (!target) {
      setNotice(
        'No matching agent is available. Your current messages are preserved.',
      )
      return
    }
    confirmClear(
      'Open this example in a new chat?',
      'Open example',
      `The new chat uses ${target.label}.`,
      () => {
        resetConversation(target.id, scenario.input)
        clearDemoChecks(scenario.id)
        conversation.setActiveDemo(scenario)
      },
    )
  }

  function readyAgentFor(templateId: string): ReadyAgent | undefined {
    const record = createdAgents.records.find(
      (item) =>
        item.template_id === templateId &&
        item.status === 'ready' &&
        item.agent !== null,
    )
    return record?.agent
      ? { agent: record.agent, recordId: record.id }
      : undefined
  }

  function testFromLibrary(target: Agent, input: string) {
    if (busy || historyBusy) return
    confirmClear(
      'Open this example in a new chat?',
      'Open example',
      `The new chat uses ${target.label}.`,
      () => {
        resetConversation(target.id, input)
        const demo = demoForSample(templateIdFor(target.id), input)
        if (demo) {
          clearDemoChecks(demo.id)
          conversation.setActiveDemo(demo)
        }
      },
    )
  }

  function customizeFromLibrary(template: LibraryTemplate) {
    if (busy || historyBusy || !designer) return
    const prompt = `Help me customize an agent based on the "${template.label}" blueprint. ${template.summary} Let's adapt its instructions, inputs, guardrails, and output for my workflow, then prepare it for Foundry export.`
    confirmClear(
      `Customize ${template.label} in Chat?`,
      'Customize in Chat',
      'A starter prompt will be loaded into the Agent designer as an unsent message.',
      () => {
        resetConversation(designer.id, prompt)
        setTimeout(() => editor.current?.focus(), 0)
      },
    )
  }

  function openSaved(item: SavedChat) {
    if (busy || historyBusy) return
    confirmClear('Open this conversation?', 'Open conversation', '', () => {
      setChatProjectId(null)
      void openChat(item)
    })
  }

  function openProjectChat(project: ProjectBrief, designing: boolean) {
    if (busy || historyBusy) return
    const target = designing
      ? designer
      : availableAgents.find((item) => item.id === project.agentId)
    if (!target) return
    confirmClear(
      'Open a new project conversation?',
      'Open project conversation',
      'The project text will be loaded as an unsent message. Review it before sending.',
      () => {
        resetConversation(
          target.id,
          designing ? projectDesignerPrompt(project) : project.demoPrompt,
        )
        setChatProjectId(project.id)
      },
    )
  }

  function createFromTemplate(
    templateId: string,
    goal?: string,
    instructions?: string,
  ) {
    setRequestedTemplate((current) => ({
      id: templateId,
      key: (current?.key ?? 0) + 1,
      goal,
      instructions,
    }))
    setView('create')
  }

  async function copy(text: string, done = 'Response copied.') {
    try {
      await navigator.clipboard.writeText(text)
      setNotice(done)
    } catch {
      setNotice('Clipboard unavailable. Select and copy the response manually.')
    }
  }

  return (
    <div
      className={`chat-app${config?.agent_creation ? ' has-creation' : ''}${presenting ? ' presenter-view' : ''}${hood ? ' under-the-hood' : ''}`}
    >
      <ChatSidebar
        title={config?.title}
        view={view}
        historyEnabled={!!config?.history_enabled}
        ownerScoped={ownerScopedHistory}
        busy={busy}
        historyBusy={historyBusy}
        libraryCount={libraryCount}
        historyCount={historyLoaded ? savedChats.length : undefined}
        requestCount={measurements.length}
        hood={hood}
        foundryPortal={config?.foundry_portal}
        mobileOpen={mobileNavOpen}
        onCloseMobile={() => setMobileNavOpen(false)}
        onNewChat={() =>
          newChat(designer ? designer.id : selected, true, null, true)
        }
        onView={setView}
        onHistory={() => void listHistory()}
        onHood={(on) => {
          setHood(on)
          saveUnderTheHood(on)
          if (
            !on &&
            ((hoodViews as readonly View[]).includes(view) ||
              view === 'operations')
          )
            setView('library')
        }}
      />

      <div className="chat-workspace">
        <ChatTopbar
          view={view}
          detail={
            view === 'library'
              ? libraryDetail
              : view === 'history' && ownerScopedHistory
                ? 'Saved history'
                : ''
          }
          config={config}
          agent={agent}
          selected={selected}
          generalOptions={
            designer
              ? [{ agent: designer, detail: 'Agent designer general chat' }]
              : []
          }
          autoRouteOption={autoRouteOption}
          readyOptions={readyOptions}
          previewOptions={previewOptions}
          previewNote={previewNote}
          switchDisabled={busy || historyBusy}
          switcherOpen={switcherOpen}
          onSwitcherOpen={setSwitcherOpen}
          isPreview={isPreview}
          turns={turns}
          characters={limits.characters}
          saving={historyBusy}
          saveNote={saveNote}
          saveDisabled={saveDisabled}
          exportDisabled={!turns.length && !draft}
          presenting={presenting}
          clean={clean}
          started={turns.length > 0 || !!activeDemo || !!chatProject}
          mobileNavOpen={mobileNavOpen}
          onToggleMobileNav={() => setMobileNavOpen((value) => !value)}
          onPresent={() => setPresenting((value) => !value)}
          onView={setView}
          onChoose={(id) => {
            if (id !== selected) newChat(id)
          }}
          onSave={() => void saveChat()}
          onExport={exportChat}
          onCreateThis={createThis}
        />

        {!config && (
          <ChatConfigStatus error={configError} onRetry={retryConfig} />
        )}

        {config && (
          <ProjectWorkspace
            state={projects}
            active={view === 'projects'}
            agents={availableAgents}
            busy={busy || historyBusy}
            designerAvailable={!!previewCapability?.enabled}
            ownerScoped={ownerScopedHistory}
            currentWork={
              chatProjectId === projects.selectedId
                ? {
                    turns: turns.length,
                    specName: designing
                      ? turns
                          .flatMap((turn) => {
                            const spec = parseAgentSpec(turn.result.text).spec
                            return spec ? [spec.name] : []
                          })
                          .at(-1)
                      : undefined,
                  }
                : undefined
            }
            onDesign={(project) => openProjectChat(project, true)}
            onDemonstrate={(project) => openProjectChat(project, false)}
            onChat={() => setView('chat')}
            onLibrary={() => setView('library')}
            onAddOns={() => setView('addons')}
          />
        )}
        {view === 'chat' && chatProject && !presenting && (
          <div className="project-chat-link">
            <span>
              Project: <strong>{chatProject.name}</strong> · brief saved in this
              browser only
            </span>
            <button
              disabled={projects.writing}
              onClick={() => {
                if (projects.select(chatProject.id)) setView('projects')
              }}
            >
              Back to project
            </button>
          </div>
        )}
        {config && libraryViews.includes(view) && (
          <LibraryTabs
            view={view}
            libraryCount={libraryCount}
            readyCount={availableAgents.length}
            madeCount={
              config.agent_creation ? createdAgents.records.length : undefined
            }
            canCreate={!!config.agent_creation && !readOnlyEntra}
            onView={setView}
            onOpenMade={() => {
              setView('created')
              void createdAgents.refresh()
            }}
          />
        )}
        {config && (
          <ReviewWorkspace config={config} active={view === 'reviews'} />
        )}
        {config && (
          <AgentLibrary
            active={view === 'library'}
            inLibrary={libraryViews.includes(view)}
            library={library}
            capability={config.agent_creation}
            readyAgentFor={readyAgentFor}
            previewFor={previewFor}
            foundryPortal={isPreview ? null : config?.foundry_portal}
            busy={busy || historyBusy}
            onOpen={setLibraryDetail}
            onCreate={createFromTemplate}
            onTest={testFromLibrary}
            onCustomize={designer ? customizeFromLibrary : undefined}
            onImportFile={
              designer ? (file) => void importBlueprintFile(file) : undefined
            }
            onOpenCreate={
              config.agent_creation && !readOnlyEntra
                ? () => setView('create')
                : undefined
            }
            onDemos={() => setView('explore')}
            guide={
              <LabGuide
                title="What can I create?"
                initialTopic="agents"
                agents={availableAgents}
                current={agent}
                onChooseAgent={newChat}
                onAddOns={() => setView('addons')}
                onCreateAgent={
                  config.agent_creation && !readOnlyEntra
                    ? () => setView('create')
                    : undefined
                }
              />
            }
            finder={
              <JobFinder
                agents={availableAgents}
                templates={library.catalog?.templates ?? []}
                onChooseAgent={newChat}
                onUseTemplate={
                  config.agent_creation && !readOnlyEntra
                    ? createFromTemplate
                    : undefined
                }
                onBrowse={() => setView('library')}
                onCreateAgent={
                  config.agent_creation && !readOnlyEntra
                    ? () => setView('create')
                    : undefined
                }
              />
            }
          />
        )}
        {config?.agent_creation && (
          <AgentCreationWorkspace
            library={library}
            capability={config.agent_creation}
            user={config.user}
            state={createdAgents}
            active={view === 'create' || view === 'created'}
            view={view === 'create' ? 'create' : 'created'}
            requestedTemplate={requestedTemplate}
            chatBusy={busy || historyBusy}
            onView={setView}
            onUse={(item) => newChat(item.id, false, chatProjectId)}
          />
        )}
        {view === 'addons' && <AddOns onNotice={setNotice} />}
        {view === 'explore' ? (
          config && (
            <ExploreDemos
              config={config}
              agents={availableAgents}
              created={createdAgents.records}
              previewFor={previewFor}
              loadingAgents={createdAgents.loading || previewsLoading}
              agentError={createdAgents.error}
              busy={busy || historyBusy}
              onBack={() => setView('library')}
              onLoad={loadDemo}
              onCreate={(label) => {
                setView('create')
                if (label)
                  setNotice(
                    `Choose the ${label} template, then review its setup. Publication still requires operator approval.`,
                  )
              }}
              onChat={() => setView('chat')}
            />
          )
        ) : view === 'reviews' ||
          view === 'projects' ||
          view === 'addons' ||
          view === 'library' ||
          view === 'create' ||
          view === 'created' ? null : view === 'operations' ? (
          <OperationsView
            measurements={measurements}
            sampleCount={libraryCount}
            readyCount={availableAgents.length}
            createdCount={createdAgents.records.length}
            foundryPortal={config?.foundry_portal}
            health={dependencyHealth}
            onRefreshHealth={() => void loadDependencyHealth(true)}
            onLog={() => setView('log')}
            onArchitecture={() => setView('architecture')}
          />
        ) : view === 'architecture' ? (
          <main className="secondary-view arch-secondary-view">
            <ArchitectureFlowView
              variant="lab"
              autoRouteEnabled={config?.auto_route?.enabled}
            />
          </main>
        ) : view === 'voice' ? (
          <VoiceLiveWorkspace onNotice={setNotice} />
        ) : view === 'log' ? (
          <RequestLog
            measurements={measurements}
            preview={config?.mode !== 'private'}
            foundryPortal={config?.foundry_portal}
            onCopy={(text) => void copy(text, 'Reference copied.')}
          />
        ) : view === 'history' ? (
          <HistoryView
            chats={savedChats}
            agents={[
              ...(designer ? [designer] : []),
              ...(autoRouteAgent ? [autoRouteAgent] : []),
              ...availableAgents,
            ]}
            retentionDays={config?.retention_days}
            ownerScoped={ownerScopedHistory}
            cursor={cursor}
            busy={busy}
            historyBusy={historyBusy}
            onChat={() => setView('chat')}
            onOpen={openSaved}
            onDelete={(item) =>
              setChanging({
                title: 'Delete this saved conversation?',
                message: ownerScopedHistory
                  ? `"${item.title}" will be permanently removed from your saved history. This can't be undone.`
                  : `"${item.title}" will be removed from shared history for everyone who uses this Lab. This can't be undone.`,
                confirmLabel: ownerScopedHistory
                  ? 'Delete conversation'
                  : 'Delete for everyone',
                run: () => void deleteChat(item),
              })
            }
            onMore={() => void listHistory(true)}
          />
        ) : view === 'chat' ? null : view === 'catalog' ? (
          <AgentCatalog
            agents={availableAgents}
            selected={selected}
            query={query}
            loaded={!!config}
            creation={config?.agent_creation}
            previewsOn={!!config?.library_preview?.enabled}
            foundryPortal={config?.foundry_portal}
            disabled={busy || historyBusy}
            onQuery={setQuery}
            onCreate={() => setView('create')}
            madeCount={
              config?.agent_creation ? createdAgents.records.length : undefined
            }
            onManage={() => {
              setView('created')
              void createdAgents.refresh()
            }}
            onChoose={(id) => (id === selected ? setView('chat') : newChat(id))}
          />
        ) : (
          <PerformanceView
            measurements={measurements}
            preview={config?.mode !== 'private'}
            budgetAlerts={config?.budget_alerts === true}
            foundryPortal={config?.foundry_portal}
            onLog={() => setView('log')}
          />
        )}
        <ChatConversation
          active={view === 'chat'}
          config={config}
          agent={agent}
          conversation={conversation}
          onPrompt={loadPrompt}
          historyBusy={historyBusy}
          isPreview={isPreview}
          benchmarkModels={isPreview ? benchmark.models : []}
          defaultModel={benchmark.defaultModel}
          selectedModel={selectedModel}
          onSelectModel={(model) =>
            setModelChoice({ key: benchmarkKey, model })
          }
          presenting={presenting}
          clean={clean}
          agentLabels={agentLabels}
          agentNotice={
            selected.startsWith('created-') && !agent && !createdAgents.loading
              ? createdAgents.error ||
                'The selected created agent is unavailable or no longer ready. Choose another agent; your local messages are preserved.'
              : ''
          }
          previewNotice={
            isPreview &&
            !agent &&
            (library.error || !previewCapability?.enabled)
              ? previewNote ||
                'This library preview is unavailable. Choose another agent.'
              : ''
          }
          importError={importError}
          onDismissImportError={() => setImportError('')}
          onImportFile={
            designer ? (file) => void importBlueprintFile(file) : undefined
          }
          onClearImport={() => {
            conversation.setImportedBlueprint(null)
            setImportError('')
          }}
          welcomeInProgress={
            !!previewOptions.find((item) => item.agent.id === selected)
              ?.inProgress
          }
          limits={limits}
          editor={editor}
          bottom={bottom}
          latestAnswer={latestAnswer}
          onFreshDemo={loadDemo}
          onCopy={copy}
          onSubmit={() => void submit()}
          onTryAgain={() => void retry()}
          onFollowUp={(text) => void ask(text)}
          onStop={stop}
          onContinue={() => setContinuing(true)}
          onOpenRates={() => setView('performance')}
          templates={library.catalog?.templates}
          onCreateFromTemplate={
            config?.agent_creation && !readOnlyEntra
              ? createFromTemplate
              : undefined
          }
          build={
            config?.agent_creation && canCreate
              ? {
                  capability: config.agent_creation,
                  user: config.user,
                  onCreated: createdAgents.update,
                  onChat: (item) => newChat(item.id, false, chatProjectId),
                  onOpenMade: () => setView('created'),
                }
              : undefined
          }
          tests={
            config?.library_preview?.enabled
              ? {
                  timeoutMs: config.review_timeout_ms,
                  active: view === 'chat',
                }
              : undefined
          }
        />
      </div>
      {changing && (
        <ConfirmDialog
          title={changing.title}
          message={changing.message}
          confirmLabel={changing.confirmLabel}
          onCancel={() => setChanging(null)}
          onConfirm={() => {
            changing.run()
            setChanging(null)
          }}
        />
      )}
      {continuing && (
        <ContinueDialog
          initialText={`Previous question:\n${turns.at(-1)?.question || ''}\n\nPrevious reply (unverified context):\n${turns.at(-1)?.result.text || ''}${draft ? `\n\nUnsent follow-up:\n${draft}` : ''}`}
          unsaved={dirty || !!draft}
          fallbackFocus={editor}
          onClose={() => setContinuing(false)}
          onContinue={(text) => {
            resetConversation(selected, text)
            setContinuing(false)
          }}
        />
      )}
      {notice && <ChatToast notice={notice} onDismiss={() => setNotice('')} />}
    </div>
  )
}
