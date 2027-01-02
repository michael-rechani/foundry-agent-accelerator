import { useCallback, useEffect, useEffectEvent, useState } from 'react'
import './chat.css'
import {
  resolveBenchmarkModels,
  resolveSelectedModel,
  selectedModelOverride,
} from './benchmark-models'
import { useWorkspaceConfig, type Agent } from './workspace-config'
import { canPublishAgent, isEntraAuth, isEntraReadOnly } from './entra-access'
import { ConfirmDialog } from './ConfirmDialog'
import { ContinueDialog } from './ContinueDialog'
import { AgentCreationWorkspace } from './AgentCreationWorkspace'
import { useCreatedAgents } from './agent-creation-client'
import { agentDisplayName } from './agent-names'
import { ChatSidebar, type View } from './ChatSidebar'
import {
  benchmarkViews,
  runHash,
  runIdForHash,
  setupViews,
  traceIdForHash,
  viewForHash,
} from './navigation'
import { AppShell } from './AppShell'
import {
  BenchmarkGuidance,
  BenchmarkOverview,
  BenchmarkSteps,
} from './benchmarks/BenchmarksArea'
import {
  ComparePage,
  type CompareSelection,
} from './benchmarks/compare/ComparePage'
import { AgentLibrary } from './AgentLibrary'
import { ChatTopbar } from './ChatTopbar'
import { useScorecards } from './scorecards-client'
import { ChatConfigStatus } from './ChatConfigStatus'
import { buildAutoRouteAgent } from './auto-route'
import { ChatConversation } from './ChatConversation'
import { ChatToast, type ToastTone } from './ChatToast'
import { HistoryView, type SavedChat } from './HistoryView'
import { PerformanceView } from './PerformanceView'
import { EvaluateReportPage } from './evaluate-report/EvaluateReportPage'
import { TrendsView } from './evaluate-report/trends/TrendsView'
import { reportIdOf } from './evaluate-report/trends/trends-model'
import { EvaluateAgentView, RunPanel } from './EvaluateAgentView'
import { ConnectStep } from './benchmarks/ConnectStep'
import { BenchmarkPresenter } from './benchmarks/BenchmarkPresenter'
import { BenchmarkImprove } from './benchmarks/BenchmarkImprove'
import type {
  BenchmarkEvidence,
  Improvement,
  SubmittedQuestion,
} from './benchmarks/benchmark-evidence'
import type { EvaluateRun } from './evaluate'
import {
  draftForRun,
  emptyBenchmarkDraft,
  type BenchmarkDraft,
} from './benchmarks/benchmark-draft'
import { useReportList } from './experiments-client'
import { reportForAgent } from './experiments'
import type { Measurement } from './performance-stats'
import { RequestLog } from './RequestLog'
import { OperationsView } from './OperationsView'
import { ArchitectureFlowView } from './architecture/ArchitectureFlowView'
import {
  buildLiveHealthOverview,
  findMeasurementByTarget,
} from './architecture/troubleshooting'
import { VoiceLiveWorkspace } from './voice/VoiceLiveWorkspace'
import { isPreviewId, previewTemplateId } from './library-catalog'
import { DESIGNER_ID, isDesignerId } from './agent-designer'
import { parseAgentSpec } from './agent-spec'
import { blueprintFromFlagshipAgent, parseBlueprintFile } from './bundle-import'
import {
  agentForDemo,
  demoForSample,
  type DemoScenario,
} from './demo-scenarios'
import { hoodViews, loadUnderTheHood, saveUnderTheHood } from './under-the-hood'
import { chatLimits, exportConversation } from './chat-helpers'
import { composePromptWithAttachment } from './file-attachments'
import { clearDemoChecks, exportDemoChecks } from './demo-checks'
import { useChatHistory } from './use-chat-history'
import { useChatSubmit } from './use-chat-submit'
import { useChatView } from './use-chat-view'
import {
  useAutoGrowEditor,
  useConversationScroll,
  useUnsavedWarning,
} from './use-chat-effects'
import { useConversation, type Conversation } from './use-conversation'
import { useDependencyHealth } from './use-dependency-health'
import { useLibraryPreviews } from './use-library-previews'
import { useMarkdownLoadFailed } from './markdown-loader'
import { useSessionWarm } from './use-session-warm'

// A change that would clear the chat on screen, held until the person agrees.
type PendingChange = {
  title: string
  message: string
  confirmLabel: string
  run: () => void
}

export default function ChatWorkspace() {
  const markdownLoadFailed = useMarkdownLoadFailed()
  const {
    config,
    error: configError,
    retry: retryConfig,
    changeAvailability,
  } = useWorkspaceConfig()
  const { view, setView } = useChatView(config)
  const reportList = useReportList(
    view === 'library' || view === 'experiments' || view === 'evaluate',
  )
  const [evaluateReportId, setEvaluateReportId] = useState('')
  const [evaluateAgent, setEvaluateAgent] = useState('')
  const [evaluateRunId, setEvaluateRunId] = useState(() =>
    runIdForHash(window.location.hash),
  )
  useEffect(() => {
    function followRunLink() {
      if (viewForHash(window.location.hash) === 'evaluate')
        setEvaluateRunId(runIdForHash(window.location.hash))
    }
    window.addEventListener('hashchange', followRunLink)
    window.addEventListener('popstate', followRunLink)
    return () => {
      window.removeEventListener('hashchange', followRunLink)
      window.removeEventListener('popstate', followRunLink)
    }
  }, [])
  const [presentingBenchmark, setPresentingBenchmark] = useState(false)
  const [referenceEvidence, setReferenceEvidence] =
    useState<BenchmarkEvidence | null>(null)
  const [labEvidence, setLabEvidence] = useState<EvaluateRun | null>(null)
  const [compareSelection, setCompareSelection] =
    useState<CompareSelection | null>(null)
  // A Benchmark over several targets, followed on the Run step until it opens in Compare.
  const [evaluateComparisonId, setEvaluateComparisonId] = useState('')
  const [compareEvidence, setCompareEvidence] =
    useState<BenchmarkEvidence | null>(null)
  const [submitted, setSubmitted] = useState<{
    runId: string
    questions: SubmittedQuestion[]
  } | null>(null)
  const [designFindings, setDesignFindings] = useState<Improvement[]>([])
  // Improve explains the results someone came from: a comparison, or a single run or scorecard.
  const [comparedLast, setComparedLast] = useState(view === 'compare')
  if (
    (view === 'compare' && !comparedLast) ||
    ((view === 'evaluate' || view === 'experiments') && comparedLast)
  )
    setComparedLast(view === 'compare')
  const improvesComparison =
    view === 'improve' && comparedLast && !!compareEvidence
  const benchmarkEvidence: BenchmarkEvidence | null =
    view === 'compare' || improvesComparison
      ? compareEvidence
      : evaluateRunId
        ? labEvidence?.runId === evaluateRunId && labEvidence.report
          ? { report: labEvidence.report, setupId: '', origin: 'lab' }
          : null
        : referenceEvidence
  function showRun(runId: string) {
    setEvaluateRunId(runId)
    window.history.replaceState(window.history.state, '', runHash(runId))
  }
  const onRunOpened = (runId: string, questions?: SubmittedQuestion[]) => {
    setEvaluateComparisonId('')
    showRun(runId)
    setReferenceEvidence(null)
    setSubmitted(questions ? { runId, questions } : null)
  }
  const [benchmarkDraft, setBenchmarkDraft] = useState(emptyBenchmarkDraft)
  const updateBenchmarkDraft = useCallback(
    (next: BenchmarkDraft) => {
      if (
        next.agent !== benchmarkDraft.agent ||
        next.version !== benchmarkDraft.version
      )
        setEvaluateRunId('')
      setBenchmarkDraft(next)
      setEvaluateAgent(next.agent)
    },
    [benchmarkDraft.agent, benchmarkDraft.version],
  )
  const openBenchmarkRun = (runId: string, target: string) => {
    setEvaluateComparisonId('')
    const next = draftForRun(benchmarkDraft, target)
    setBenchmarkDraft(next)
    setEvaluateAgent(next.agent)
    setEvaluateRunId(runId)
    setReferenceEvidence(null)
  }
  const [seenBenchmarkView, setSeenBenchmarkView] = useState(view)
  if (seenBenchmarkView !== view) {
    setSeenBenchmarkView(view)
    if (view === 'configure' || view === 'connect') {
      setEvaluateRunId('')
      setReferenceEvidence(null)
    }
    if (seenBenchmarkView === 'build') setDesignFindings([])
    if (!benchmarkViews.includes(view)) setPresentingBenchmark(false)
  }
  const {
    library,
    previewCapability,
    previewList,
    designer,
    previewFor,
    previewNote,
    previewOptions,
  } = useLibraryPreviews(config, view)
  const createdAgents = useCreatedAgents(config?.agent_creation)
  const availability = config?.agent_availability
  const canConnectFoundry =
    config?.mode === 'private' && config.lab_evaluations?.enabled
  const availableAgents: Agent[] = [
    ...(config?.agents || []),
    ...createdAgents.records
      .map((record) => record.agent)
      .filter((item): item is Agent => item !== null),
    ...(availability?.linked_agents ?? []),
  ]
  const enabledIds = new Set(availability?.enabled_agent_ids)
  const chatAgents = availability
    ? availableAgents.filter((item) => enabledIds.has(item.id))
    : availableAgents
  const autoRouteAgent = buildAutoRouteAgent(config, chatAgents)
  const defaultTryAgent =
    autoRouteAgent?.id ??
    chatAgents.find((item) => item.id === config?.default_agent)?.id ??
    chatAgents[0]?.id
  const autoRouteNote =
    availability && !autoRouteAgent
      ? !availability.storage_available
        ? 'Chat availability could not be loaded. Refresh Browse agents or ask your Lab operator.'
        : availability.linked_agents?.length
          ? 'Auto-Route needs at least two enabled agents that can answer directly. Linked versions count only when included in Auto-Route.'
          : 'Auto-Route needs at least two enabled agents that can answer directly.'
      : undefined
  // Separate threads and attachments, even when switching via Back or a deep link.
  const chat = useConversation(defaultTryAgent)
  const design = useConversation(DESIGNER_ID)
  const conversation = view === 'build' ? design : chat
  const { selected, draft, turns, dirty, activeDemo, saved } = conversation
  const busy = chat.busy || design.busy
  const [scorecardsRequested, setScorecardsRequested] = useState(false)
  const scorecardsState = useScorecards(Boolean(config && scorecardsRequested))
  const [voiceTemplateId, setVoiceTemplateId] = useState<string | undefined>(
    undefined,
  )
  const [toast, setToast] = useState<{ text: string; tone: ToastTone } | null>(
    null,
  )
  const setNotice = useCallback((text: string) => {
    setToast(text ? { text, tone: 'success' } : null)
  }, [])
  const [importError, setImportError] = useState('')
  const [measurements, setMeasurements] = useState<Measurement[]>([])
  const [modelChoice, setModelChoice] = useState<{
    key: string
    model: string
  } | null>(null)
  const [continuing, setContinuing] = useState(false)
  const [changing, setChanging] = useState<PendingChange | null>(null)
  const [presenting, setPresenting] = useState(false)
  const [hood, setHood] = useState(loadUnderTheHood)
  const [traceTarget, setTraceTarget] = useState<{
    id: string | null
    seq: number
  }>(() => {
    const initial = traceIdForHash(window.location.hash)
    return { id: initial, seq: initial ? 1 : 0 }
  })
  const [mobileNavOpen, setMobileNavOpen] = useState(false)
  const closeMobileNav = useCallback(() => setMobileNavOpen(false), [])
  const [requestedTemplate, setRequestedTemplate] = useState<{
    id: string
    key: number
    goal?: string
    instructions?: string
  } | null>(null)
  const { dependencyHealth, loadDependencyHealth } = useDependencyHealth(
    view,
    config?.mode,
  )
  const inspectTrace = (referenceOrId?: string) => {
    const trimmed = referenceOrId?.trim() || ''
    let resolvedId: string | null = trimmed || null
    if (!resolvedId && measurements.length > 0) {
      const latestFailed = [...measurements]
        .reverse()
        .find(
          (m) =>
            m.outcome === 'failed' ||
            m.outcome === 'timed-out' ||
            (m.failedTools?.length ?? 0) > 0,
        )
      resolvedId =
        latestFailed?.id ?? measurements[measurements.length - 1]?.id ?? null
    }
    setTraceTarget((prev) => ({ id: resolvedId, seq: prev.seq + 1 }))
    setView('architecture')
  }
  const onHashTrace = useEffectEvent((target: string) => {
    // The router already shows the page; calling setView would push the bare
    // hash and trap the Back button.
    setTraceTarget((prev) => ({ id: target, seq: prev.seq + 1 }))
  })
  useEffect(() => {
    const syncTraceHash = () => {
      const target = traceIdForHash(window.location.hash)
      if (target) onHashTrace(target)
    }
    window.addEventListener('hashchange', syncTraceHash)
    window.addEventListener('popstate', syncTraceHash)
    return () => {
      window.removeEventListener('hashchange', syncTraceHash)
      window.removeEventListener('popstate', syncTraceHash)
    }
  }, [])
  const failedMeasurementCount = measurements.filter(
    (m) =>
      m.outcome === 'failed' ||
      m.outcome === 'timed-out' ||
      (m.failedTools?.length ?? 0) > 0,
  ).length
  const degradedDependencyCount =
    dependencyHealth && !dependencyHealth.loading
      ? dependencyHealth.authExpired || dependencyHealth.error
        ? 1
        : buildLiveHealthOverview(
            dependencyHealth,
            [],
            'streamlined',
          ).services.filter((service) => service.status === 'error').length
      : 0
  const troubleshootAlertCount =
    failedMeasurementCount + degradedDependencyCount
  const {
    historyBusy: loadingHistory,
    savedChats,
    historyLoaded,
    cursor,
    listHistory,
    loadRecent,
    saveChat,
    openChat,
    deleteChat,
  } = useChatHistory({
    config,
    conversation,
    chat,
    design,
    availableAgents,
    createdAgents,
    setView,
    setNotice,
  })
  const historyBusy = loadingHistory || (busy && !conversation.busy)
  const loadLinkedHistory = useEffectEvent(() => {
    if (!historyLoaded && !historyBusy) void listHistory()
  })
  useEffect(() => {
    if (view === 'history' && config?.history_enabled) loadLinkedHistory()
  }, [view, config?.history_enabled])
  const loadSidebarRecent = useEffectEvent(() => void loadRecent())
  useEffect(() => {
    if (config?.history_enabled && view !== 'history') loadSidebarRecent()
  }, [config?.history_enabled, view])
  const isPreview = isPreviewId(selected)
  const designing = isDesignerId(selected)
  const previewTemplate = designing ? undefined : previewTemplateId(selected)
  const agent = designing
    ? designer
    : autoRouteAgent && selected === autoRouteAgent.id
      ? autoRouteAgent
      : (isPreview ? previewList : chatAgents).find(
          (item) => item.id === selected,
        )
  const chatAvailabilityNotice =
    availability && !agent && !isPreview && !designing
      ? selected
        ? 'This agent is no longer available in Chat. Choose an enabled agent; your draft and messages are preserved.'
        : !availability.storage_available
          ? 'Chat availability is temporarily unavailable.'
          : availability.can_manage
            ? 'Enable an agent under Browse agents to start a chat.'
            : 'Ask your Lab operator to enable an agent under Browse agents.'
      : undefined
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
  const readyOptions = chatAgents.map((item) => ({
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
  const composedDraft = composePromptWithAttachment(
    draft,
    conversation.attachment,
  )
  const limits = chatLimits({
    config,
    turns,
    draft: composedDraft,
    selected,
    thread: conversation.thread,
    model: modelOverride,
    importedBlueprint: conversation.importedBlueprint,
  })
  const specWork =
    !!design.importedBlueprint ||
    design.turns.some((turn) => parseAgentSpec(turn.result.text).spec)
  const unsaved =
    busy ||
    specWork ||
    [chat, design].some(
      (thread) => thread.dirty || !!thread.draft || !!thread.attachment,
    )
  const libraryCount = library.catalog?.templates.length
  // Keep the top bar minimal during the general Agent Designer conversation
  // until a specific agent is chosen; once a reply exists, Save & Export appear.
  const clean = designing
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
  const startAgent =
    designer || (config?.agent_creation && !readOnlyEntra)
      ? () => openBuild()
      : undefined
  const createThis =
    agent && previewTemplate && config?.agent_creation && !readOnlyEntra
      ? () => createFromTemplate(previewTemplate)
      : undefined

  useUnsavedWarning(unsaved)
  useSessionWarm(
    config ?? undefined,
    agent,
    conversation.thread,
    turns.length > 0,
    view === 'chat',
  )
  const { bottom, latestAnswer } = useConversationScroll(
    view,
    busy,
    turns,
    activeDemo,
    conversation.streaming?.text,
  )
  const editor = useAutoGrowEditor(draft, view)
  const [switcherOpen, setSwitcherOpen] = useState(false)
  const { submit, retry, stop } = useChatSubmit({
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
    target: Conversation,
    title: string,
    confirmLabel: string,
    lead: string,
    run: () => void,
    sourceAgent?: string,
  ) {
    const { draft, seed, dirty } = target
    const draftEdited =
      (draft.trim() !== '' && draft !== seed) || !!target.attachment
    const losesDesign = target === design && specWork
    if (!dirty && !draftEdited && !losesDesign) {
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
        losesDesign
          ? 'The draft, test results, accepted instructions, and publication details will be cleared. Remote work may continue and incur charges.'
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
    fromNewChatButton = false,
  ) {
    if (busy || historyBusy) return
    if (isDesignerId(agentId)) {
      openBuild('build')
      return
    }
    if (
      availability &&
      agentId &&
      agentId !== autoRouteAgent?.id &&
      !isPreviewId(agentId) &&
      !enabledIds.has(agentId)
    ) {
      setView('library')
      return
    }
    const start = () => {
      // New chat follows availability until the user chooses an agent or starts a draft.
      resetConversation(fromNewChatButton ? '' : agentId)
      // The sidebar button can be pressed from any view, so land in the box.
      if (focusEditor) setTimeout(() => editor.current?.focus(), 0)
    }
    if (fromNewChatButton || agentId === chat.selected)
      confirmClear(
        chat,
        'Start a new chat?',
        'Start new chat',
        '',
        start,
        fromNewChatButton && agentId !== chat.selected
          ? agentLabel(chat.selected)
          : undefined,
      )
    else
      confirmClear(
        chat,
        `Switch to ${agentLabel(agentId) || 'this agent'}?`,
        'Switch agent',
        'Switching agents starts a new chat.',
        start,
      )
  }

  function resetConversation(
    agentId: string,
    initialDraft = '',
    targetView: 'chat' | 'build' = isDesignerId(agentId) ? 'build' : 'chat',
  ) {
    const target = isDesignerId(agentId) ? design : chat
    target.reset(agentId, initialDraft)
    if (target === design) setDesignFindings([])
    setNotice('')
    setImportError('')
    setView(targetView)
  }

  function openTry() {
    setView('chat')
  }

  function openBuild(
    subview?: 'build' | 'create',
    findings: Improvement[] = [],
  ) {
    const targetView =
      subview ??
      (designer ? 'build' : config?.agent_creation ? 'create' : 'chat')
    if (targetView !== 'build') {
      setView(targetView)
      return
    }
    if (!designer) {
      if (config?.agent_creation) setView('create')
      return
    }
    if (findings.length) setDesignFindings(findings)
    setView('build')
  }

  function showRecordedAnswer(scenario?: DemoScenario) {
    if (scenario && config?.mode === 'preview')
      void chat.showRecorded(scenario.templateId, scenario.input)
  }

  function tryAgentExample(target: Agent, scenario?: DemoScenario) {
    if (busy || historyBusy) return
    const input = scenario?.input ?? target.prompts[0]?.text ?? ''
    if (!input) {
      newChat(target.id, true)
      return
    }
    const run = () => {
      resetConversation(target.id, input, 'chat')
      if (scenario) {
        clearDemoChecks(scenario.id)
        chat.setActiveDemo(scenario)
        showRecordedAnswer(scenario)
      }
      setTimeout(() => editor.current?.focus(), 0)
    }
    if (
      target.id === chat.selected &&
      !chat.turns.length &&
      !chat.attachment &&
      (!chat.draft.trim() || chat.draft === input)
    ) {
      run()
      return
    }
    confirmClear(
      chat,
      'Open this example in a new chat?',
      'Open example',
      `The new chat uses ${target.label}.`,
      run,
    )
  }

  function openVoiceFor(templateId: string) {
    setVoiceTemplateId(templateId)
    setView('voice')
  }

  function customizeAgent(target: Agent) {
    if (busy || historyBusy) return
    if (designer) {
      const matchingTemplate = library.catalog?.templates.find(
        (item) => item.id === target.id,
      )
      const blueprint = blueprintFromFlagshipAgent(target, matchingTemplate)
      const load = () => {
        resetConversation(designer.id, '', 'build')
        design.setImportedBlueprint(blueprint)
        setNotice(`Loaded "${blueprint.spec.name}" ready to customize.`)
        setTimeout(() => editor.current?.focus(), 0)
      }
      confirmClear(
        design,
        `Customize ${target.label} in the designer?`,
        'Customize agent',
        'This replaces your current design with an editable copy. The original agent stays unchanged.',
        load,
        designer.label,
      )
      return
    }
    if (canCreate) {
      createFromTemplate(target.id)
    }
  }

  async function importBlueprintFile(file: File) {
    if (busy || historyBusy || !designer) return
    setImportError('')
    try {
      const imported = await parseBlueprintFile(file)
      const load = () => {
        resetConversation(designer.id)
        design.setImportedBlueprint(imported)
        setNotice(
          `Imported "${imported.spec.name}" as a draft. Nothing was published.`,
        )
        setTimeout(() => editor.current?.focus(), 0)
      }
      confirmClear(
        design,
        `Replace your design with "${imported.spec.name}"?`,
        'Import draft',
        'This opens the imported draft in Design. Your Chat stays as it is.',
        load,
      )
    } catch (caught) {
      const message =
        caught instanceof Error ? caught.message : 'Could not import that file.'
      setImportError(message)
      setView('build')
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
      chatAgents,
      availability
        ? createdAgents.records.filter((item) => enabledIds.has(item.id))
        : createdAgents.records,
      previewFor,
    )
    if (!target) {
      setNotice(
        'No matching agent is available. Your current messages are preserved.',
      )
      return
    }
    confirmClear(
      chat,
      'Open this example in a new chat?',
      'Open example',
      `The new chat uses ${target.label}.`,
      () => {
        resetConversation(target.id, scenario.input)
        clearDemoChecks(scenario.id)
        chat.setActiveDemo(scenario)
        showRecordedAnswer(scenario)
      },
    )
  }

  function openSaved(item: SavedChat) {
    if (busy || historyBusy) return
    confirmClear(
      isDesignerId(item.agent_id) ? design : chat,
      'Open this conversation?',
      'Open conversation',
      '',
      () => {
        void openChat(item)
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

  async function copy(
    text: string,
    done = 'Response copied.',
    failed = 'Clipboard unavailable. Select and copy the response manually.',
  ): Promise<boolean> {
    try {
      await navigator.clipboard.writeText(text)
      setToast({ text: done, tone: 'success' })
      return true
    } catch {
      setToast({ text: failed, tone: 'error' })
      return false
    }
  }

  const evaluateTarget = (agentId: string) => {
    setEvaluateReportId('')
    setEvaluateRunId('')
    setEvaluateComparisonId('')
    setReferenceEvidence(null)
    const linked = availability?.linked_agents?.find(
      (item) => item.id === agentId,
    )
    updateBenchmarkDraft(
      draftForRun(benchmarkDraft, linked?.foundry_target ?? agentId),
    )
    setView('evaluate')
  }
  const connectFoundry = () => {
    updateBenchmarkDraft({ ...emptyBenchmarkDraft(), testSet: 'custom' })
    setEvaluateRunId('')
    setEvaluateReportId('')
    setEvaluateComparisonId('')
    setLabEvidence(null)
    setSubmitted(null)
    setView('connect')
  }
  const chatLink =
    canConnectFoundry && availability?.can_manage
      ? {
          availability,
          onAvailability: changeAvailability,
          onOpen: (id: string) => {
            if (id !== chat.selected && !chat.changeEmptyChatAgent(id))
              return newChat(id, true)
            openTry()
            requestAnimationFrame(() => editor.current?.focus())
          },
          onBrowse: () => setView('library'),
          disabled: busy || historyBusy,
        }
      : undefined
  const onEvaluateAgent =
    view === 'chat' &&
    agent &&
    !designing &&
    !isPreview &&
    agent.id !== autoRouteAgent?.id
      ? () => evaluateTarget(agent.id)
      : undefined

  if (presentingBenchmark && benchmarkViews.includes(view)) {
    return (
      <BenchmarkPresenter
        evidence={benchmarkEvidence}
        onExit={() => {
          setPresentingBenchmark(false)
          requestAnimationFrame(() =>
            document
              .querySelector<HTMLButtonElement>('.presenter-toggle')
              ?.focus(),
          )
        }}
        onImprove={() => {
          setPresentingBenchmark(false)
          setView('improve')
        }}
      />
    )
  }

  return (
    <AppShell
      className={`chat-app${config?.agent_creation ? ' has-creation' : ''}${presenting ? ' presenter-view' : ''}${hood ? ' under-the-hood' : ''}`}
      view={view}
      title={config?.title}
      sidebar={
        <ChatSidebar
          title={config?.title}
          view={view}
          fromCompare={improvesComparison}
          agentPages={{
            design: !!designer,
            template: !!config?.agent_creation && !readOnlyEntra,
            published: config?.agent_creation
              ? createdAgents.records.length
              : undefined,
          }}
          historyEnabled={!!config?.history_enabled}
          ownerScoped={ownerScopedHistory}
          busy={busy}
          historyBusy={historyBusy}
          historyCount={historyLoaded ? savedChats.length : undefined}
          recentChats={config?.history_enabled ? savedChats : []}
          activeChatId={
            view === 'chat' || view === 'build' ? saved?.id : undefined
          }
          requestCount={measurements.length}
          troubleshootAlertCount={troubleshootAlertCount}
          hood={hood}
          foundryPortal={config?.foundry_portal}
          mobileOpen={mobileNavOpen}
          onCloseMobile={closeMobileNav}
          onOpenRecent={openSaved}
          onNewChat={() => newChat(defaultTryAgent || '', true, true)}
          onView={(next) => {
            setTraceTarget((prev) => (prev.id ? { ...prev, id: null } : prev))
            // Benchmark pages keep the report that is already open.
            if (!benchmarkViews.includes(next)) {
              setEvaluateReportId('')
              setEvaluateAgent('')
            }
            if (next === 'chat') openTry()
            else if (next === 'build' || next === 'create') openBuild(next)
            else {
              setView(next)
              if (next === 'created') void createdAgents.refresh()
            }
          }}
          onHistory={() => void listHistory()}
          onHood={(on) => {
            setHood(on)
            saveUnderTheHood(on)
            if (
              !on &&
              ((hoodViews as readonly View[]).includes(view) ||
                view === 'operations')
            )
              setView('benchmarks')
          }}
        />
      }
      overlays={
        <>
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
          {toast && (
            <ChatToast
              notice={toast.text}
              tone={toast.tone}
              onDismiss={() => setToast(null)}
            />
          )}
        </>
      }
    >
      <>
        <ChatTopbar
          view={view}
          detail={
            view === 'experiments' && evaluateRunId
              ? 'Results from your run'
              : view === 'history' && ownerScopedHistory
                ? 'Recent chats'
                : ''
          }
          config={config}
          agent={agent}
          templateId={
            agent &&
            !createdAgents.records.some((record) => record.id === agent.id)
              ? templateIdFor(agent.id)
              : undefined
          }
          scorecards={scorecardsState.scorecards}
          selected={selected}
          autoRouteOption={autoRouteOption}
          autoRouteNote={autoRouteNote}
          readyOptions={readyOptions}
          previewOptions={previewOptions}
          previewNote={previewNote}
          switchDisabled={busy || historyBusy}
          switcherOpen={switcherOpen}
          onSwitcherOpen={setSwitcherOpen}
          isPreview={isPreview}
          configFailed={!config && !!configError}
          turns={turns}
          characters={limits.characters}
          saving={historyBusy}
          saveNote={saveNote}
          saveDisabled={saveDisabled}
          exportDisabled={!turns.length && !draft}
          presenting={!benchmarkViews.includes(view) && presenting}
          clean={clean}
          started={turns.length > 0 || !!activeDemo}
          mobileNavOpen={mobileNavOpen}
          onToggleMobileNav={() => setMobileNavOpen((value) => !value)}
          onPresent={() => {
            if (benchmarkViews.includes(view)) setPresentingBenchmark(true)
            else setPresenting((value) => !value)
          }}
          onView={setView}
          onBuild={startAgent}
          onEvaluate={hood ? undefined : onEvaluateAgent}
          onNewDesign={
            designing &&
            (turns.length || draft || specWork || design.attachment)
              ? () =>
                  confirmClear(
                    design,
                    'Start a new design?',
                    'Start new design',
                    '',
                    () => resetConversation(DESIGNER_ID),
                  )
              : undefined
          }
          onChoose={(id) => {
            if (id === selected) return chat.pinSelection()
            if (
              autoRouteAgent &&
              ((id === autoRouteAgent.id && !isPreview) ||
                (selected === autoRouteAgent.id &&
                  chatAgents.some((item) => item.id === id))) &&
              chat.changeEmptyChatAgent(id)
            ) {
              requestAnimationFrame(() => editor.current?.focus())
              return
            }
            newChat(id)
          }}
          onSave={() => void saveChat()}
          onExport={exportChat}
          onCreateThis={createThis}
          onAboutOpen={() => setScorecardsRequested(true)}
        />

        {markdownLoadFailed && (
          <div className="config-status">
            <span role="status">
              Reply formatting could not load.{' '}
              {busy
                ? 'Wait for the current reply before reloading.'
                : 'Save or copy unsaved work before reloading the Lab.'}
            </span>
            <button
              type="button"
              disabled={busy || historyBusy}
              onClick={() => window.location.reload()}
            >
              Reload Lab
            </button>
          </div>
        )}

        {view === 'build' && designFindings.length > 0 && (
          <aside
            className="benchmark-guidance benchmark-design-evidence"
            aria-label="Benchmark findings"
          >
            <div className="benchmark-width">
              <details>
                <summary>Benchmark findings from Improve</summary>
                <p>
                  The tested agent is not changed here. The findings are not
                  sent to a model.
                </p>
                {designFindings.map((finding) => (
                  <div key={finding.title}>
                    <p>{finding.evidence}</p>
                    {!!finding.cases?.length && (
                      <ul>
                        {finding.cases.map((item) => (
                          <li key={item}>{item}</li>
                        ))}
                      </ul>
                    )}
                  </div>
                ))}
              </details>
              <button
                className="eval-secondary"
                onClick={() => setDesignFindings([])}
              >
                Dismiss findings
              </button>
            </div>
          </aside>
        )}
        {setupViews.includes(view) && <BenchmarkSteps view={view} />}
        {benchmarkDraft.agent &&
          benchmarkViews.includes(view) &&
          view !== 'benchmarks' && (
            <div className="benchmark-target">
              Target:{' '}
              <strong>
                {agentDisplayName(
                  benchmarkDraft.agent.replace(/^foundry:/, ''),
                )}
                {benchmarkDraft.version ? ` v${benchmarkDraft.version}` : ''}
              </strong>
              {/* Said once, where questions and configuration are edited, not on every Benchmarks page. */}
              {setupViews.includes(view) && (
                <>
                  {' · '}Questions and configuration stay in memory in this tab
                  only.
                </>
              )}
            </div>
          )}
        {(view === 'evaluate' ||
          view === 'experiments' ||
          view === 'trends' ||
          view === 'performance') && (
          <BenchmarkGuidance view={view} labRun={!!evaluateRunId} />
        )}
        {!config && (
          <ChatConfigStatus error={configError} onRetry={retryConfig} />
        )}

        {config?.agent_creation && (
          <AgentCreationWorkspace
            library={library}
            capability={config.agent_creation}
            user={config.user}
            state={createdAgents}
            active={view === 'create' || view === 'created'}
            hasDesigner={!!designer}
            view={view === 'create' ? 'create' : 'created'}
            requestedTemplate={requestedTemplate}
            tests={
              config.library_preview?.enabled
                ? {
                    timeoutMs: config.review_timeout_ms,
                    active: view === 'create',
                  }
                : undefined
            }
            chatBusy={busy || historyBusy}
            canChat={availability ? (id) => enabledIds.has(id) : undefined}
            onView={(next) =>
              next === 'build' || next === 'create'
                ? openBuild(next)
                : setView(next)
            }
            onUse={(item) => newChat(item.id, false)}
          />
        )}
        {view === 'create' || view === 'created' ? null : view ===
          'operations' ? (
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
          <main key="live" className="secondary-view arch-secondary-view">
            <ArchitectureFlowView
              variant="lab"
              autoRouteEnabled={config?.auto_route?.enabled}
              health={dependencyHealth}
              mcpConfig={config?.mcp}
              webSearchConfig={config?.web_search}
              measurements={measurements}
              initialMeasurementId={traceTarget.id}
              initialMeasurementSeq={traceTarget.seq}
              observabilityUrl={config?.observability_url ?? null}
              onRefreshHealth={() => void loadDependencyHealth(true)}
              onTryAgent={openTry}
              onCopy={(text, done, failed) => copy(text, done, failed)}
            />
          </main>
        ) : view === 'infrastructure' ? (
          <main
            key="map"
            className="secondary-view arch-secondary-view arch-map-view"
          >
            <ArchitectureFlowView variant="standalone" />
          </main>
        ) : view === 'voice' ? (
          <VoiceLiveWorkspace
            initialTemplateId={voiceTemplateId}
            onTemplateChange={setVoiceTemplateId}
            onNotice={setNotice}
          />
        ) : view === 'log' ? (
          <RequestLog
            measurements={measurements}
            preview={config?.mode !== 'private'}
            foundryPortal={config?.foundry_portal}
            onCopy={(text) =>
              void copy(
                text,
                'Reference copied.',
                'Clipboard unavailable. Copy the reference manually.',
              )
            }
            onInspectTrace={inspectTrace}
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
            onChat={openTry}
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
        ) : view === 'library' ? (
          <AgentLibrary
            agents={availableAgents}
            activeAgentId={
              chat.turns.length || chat.draft || chat.attachment
                ? chat.selected
                : undefined
            }
            autoRoute={autoRouteAgent}
            loading={!config}
            disabled={busy || historyBusy}
            availability={availability}
            autoRouteNote={autoRouteNote}
            availabilityRefreshError={config ? configError : undefined}
            onAvailability={changeAvailability}
            onRefreshAvailability={() => {
              retryConfig()
              void createdAgents.refresh()
            }}
            onChat={(item) => {
              if (item.id !== chat.selected) return newChat(item.id, true)
              openTry()
              requestAnimationFrame(() => editor.current?.focus())
            }}
            onVoice={openVoiceFor}
            onTryExample={tryAgentExample}
            liveExamples={config?.mode === 'private'}
            onCustomize={designer || canCreate ? customizeAgent : undefined}
            onEvaluate={evaluateTarget}
            onNewAgent={startAgent}
          />
        ) : view === 'benchmarks' ? (
          <BenchmarkOverview
            draft={benchmarkDraft}
            foundryPortal={config?.foundry_portal}
            onLabAgents={() => {
              setBenchmarkDraft(emptyBenchmarkDraft())
              setEvaluateRunId('')
              setEvaluateAgent('')
              setView('configure')
            }}
            onSetup={(mode, item) => {
              const next = item
                ? draftForRun(benchmarkDraft, item.agent)
                : benchmarkDraft
              const benchmark = mode === 'benchmark'
              updateBenchmarkDraft({
                ...next,
                benchmark,
                testSet: benchmark && !next.suite ? 'standard' : 'custom',
                repeats: benchmark ? next.repeats : 1,
                compareWith: benchmark ? next.compareWith : [],
                baseline: benchmark ? next.baseline : '',
              })
              setEvaluateRunId('')
              setEvaluateComparisonId('')
              setView(
                mode === 'choose' || (!benchmark && !next.agent)
                  ? 'connect'
                  : 'configure',
              )
            }}
            onRecorded={() => {
              setEvaluateRunId('')
              setReferenceEvidence(null)
              setView('experiments')
            }}
            onOpenRun={(item) => {
              openBenchmarkRun(item.runId, item.agent)
              if (item.state === 'queued' || item.state === 'running') {
                setView('evaluate')
                showRun(item.runId)
              } else {
                setView('experiments')
              }
            }}
          />
        ) : view === 'connect' ? (
          <ConnectStep
            draft={benchmarkDraft}
            foundryPortal={config?.foundry_portal}
            onChange={updateBenchmarkDraft}
            onContinue={() => {
              setEvaluateRunId('')
              setEvaluateAgent(benchmarkDraft.agent)
              setView('configure')
            }}
            onLabAgents={() => {
              setBenchmarkDraft(emptyBenchmarkDraft())
              setEvaluateRunId('')
              setEvaluateAgent('')
              setView('configure')
            }}
          />
        ) : view === 'compare' ? (
          <ComparePage
            onEvidence={setCompareEvidence}
            saved={compareSelection}
            onSave={setCompareSelection}
            entraSignIn={
              config?.mode === 'private' &&
              (config.user?.auth_mode === 'entra' ||
                isEntraAuth(config.agent_creation))
            }
          />
        ) : view === 'improve' ? (
          <BenchmarkImprove
            evidence={benchmarkEvidence}
            fromCompare={improvesComparison}
            questions={
              !improvesComparison && submitted?.runId === evaluateRunId
                ? submitted.questions
                : []
            }
            onDesign={
              designer && !busy && !historyBusy
                ? (findings) => openBuild('build', findings)
                : undefined
            }
            foundryPortal={config?.foundry_portal}
            suite={
              !improvesComparison &&
              evaluateRunId &&
              labEvidence?.runId === evaluateRunId
                ? labEvidence.suite
                : undefined
            }
            foundryAgent={
              !improvesComparison &&
              benchmarkEvidence?.origin === 'lab' &&
              benchmarkDraft.agent.startsWith('foundry:')
                ? benchmarkDraft.agent.slice('foundry:'.length)
                : undefined
            }
          />
        ) : view === 'evaluate' || view === 'configure' ? (
          <EvaluateAgentView
            key={view}
            initialAgent={evaluateAgent}
            initialRunId={view === 'configure' ? '' : evaluateRunId}
            draft={benchmarkDraft}
            onDraftChange={updateBenchmarkDraft}
            stage={view === 'configure' ? 'configure' : undefined}
            onContinue={() => setView('evaluate')}
            onRunOpened={onRunOpened}
            comparisonId={view === 'evaluate' ? evaluateComparisonId : null}
            onComparisonOpened={(comparisonId) => {
              showRun('')
              setEvaluateComparisonId(comparisonId)
            }}
            onOpenCompare={({ picked, baseline }) => {
              setCompareSelection({
                picked,
                baseline,
                query: { ids: picked, baseline },
              })
              setEvaluateComparisonId('')
              setView('compare')
            }}
            onRunEvidence={setLabEvidence}
            chatLink={chatLink}
            onSavedRunOpened={(runId, target) => {
              openBenchmarkRun(runId, target)
              if (view !== 'evaluate') setView('evaluate')
              showRun(runId)
            }}
            importedBlueprint={design.importedBlueprint}
            referenceReportFor={(agentId) =>
              reportForAgent(reportList.reports, agentId) || undefined
            }
            onOpenReference={(reportId, agentId) => {
              setEvaluateRunId('')
              setReferenceEvidence(null)
              setEvaluateReportId(reportId)
              setEvaluateAgent(agentId)
              setView('experiments')
            }}
            onOpenChat={(agentId) => newChat(agentId, true)}
          />
        ) : view === 'experiments' && evaluateRunId ? (
          <main className="secondary-view eval-view">
            <div className="section-heading">
              <h1>Results from your run</h1>
              <p>
                Review the actual run’s checks, latency and estimated cost.
                Change your test configuration and run again to investigate a
                failure.
              </p>
            </div>
            <RunPanel
              runId={evaluateRunId}
              onEvidence={setLabEvidence}
              chatLink={chatLink}
              agentLabel={(id) => id.replace(/^foundry:/, '')}
              backLabel="Back to Benchmarks"
              onBack={() => {
                setEvaluateRunId('')
                setView('benchmarks')
              }}
            />
            <button
              className="eval-secondary"
              onClick={() => {
                setEvaluateRunId('')
                setReferenceEvidence(null)
                setView('experiments')
              }}
            >
              Browse recorded scorecards
            </button>
          </main>
        ) : view === 'experiments' ? (
          <EvaluateReportPage
            list={reportList}
            requestedReport={
              referenceEvidence?.report.experiment_id ?? evaluateReportId
            }
            requestedAgent={referenceEvidence ? '' : evaluateAgent}
            requestedSetup={referenceEvidence?.setupId}
            onEvidence={setReferenceEvidence}
            agentLabels={Object.fromEntries(
              availableAgents.map((item) => [item.id, item.label]),
            )}
          />
        ) : view === 'trends' ? (
          <TrendsView
            agentLabels={Object.fromEntries(
              availableAgents.map((item) => [item.id, item.label]),
            )}
            onEvaluate={() => setView('evaluate')}
            onOpenRun={({ runId, origin, agent: runAgent }) => {
              if (origin !== 'lab') {
                setEvaluateRunId('')
                setEvaluateAgent(runAgent)
                setEvaluateReportId(reportIdOf(runId))
                setView('experiments')
              } else {
                openBenchmarkRun(runId, runAgent)
                setView('evaluate')
                showRun(runId)
              }
            }}
          />
        ) : view === 'chat' || view === 'build' ? null : (
          <PerformanceView
            measurements={measurements}
            preview={config?.mode !== 'private'}
            budgetAlerts={config?.budget_alerts === true}
            foundryPortal={config?.foundry_portal}
            onLog={() => setView('log')}
            onOpenChat={openTry}
          />
        )}
        <ChatConversation
          key={design.thread}
          active={view === 'chat' || view === 'build'}
          config={config}
          agent={agent}
          conversation={conversation}
          design={design}
          onPrompt={loadPrompt}
          historyBusy={historyBusy}
          isPreview={isPreview}
          benchmarkModels={isPreview ? benchmark.models : []}
          defaultModel={benchmark.defaultModel}
          selectedModel={selectedModel}
          onEvaluate={hood ? onEvaluateAgent : undefined}
          onSelectModel={(model) =>
            setModelChoice({ key: benchmarkKey, model })
          }
          presenting={presenting}
          clean={clean}
          agentLabels={agentLabels}
          landing={view === 'chat' && selected === defaultTryAgent}
          onOpenLibrary={() => setView('library')}
          autoRoute={
            selected === autoRouteAgent?.id ? autoRouteAgent : undefined
          }
          onDesign={designer ? () => openBuild('build') : undefined}
          availabilityNotice={
            view === 'chat' ? chatAvailabilityNotice : undefined
          }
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
          importError={designing ? importError : ''}
          onDismissImportError={() => setImportError('')}
          onImportFile={
            designer ? (file) => void importBlueprintFile(file) : undefined
          }
          onConnectFoundry={canConnectFoundry ? connectFoundry : undefined}
          onClearImport={() => {
            design.setImportedBlueprint(null)
            setImportError('')
          }}
          welcomeInProgress={
            !!previewOptions.find((item) => item.agent.id === selected)
              ?.inProgress
          }
          startupFailed={!config && !!configError}
          limits={limits}
          editor={editor}
          bottom={bottom}
          latestAnswer={latestAnswer}
          onFreshDemo={loadDemo}
          onCopy={copy}
          onSubmit={() => void submit()}
          onTryAgain={() => void retry()}
          onStop={stop}
          onContinue={() => setContinuing(true)}
          onOpenRates={() => setView('performance')}
          onInspectTrace={inspectTrace}
          canInspectTrace={(reference) =>
            !!findMeasurementByTarget(measurements, reference)
          }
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
                  onChat: (item) => newChat(item.id, false),
                  onOpenMade: () => setView('created'),
                }
              : undefined
          }
          tests={
            config?.library_preview?.enabled
              ? {
                  timeoutMs: config.review_timeout_ms,
                  active: view === 'build',
                }
              : undefined
          }
        />
      </>
    </AppShell>
  )
}
