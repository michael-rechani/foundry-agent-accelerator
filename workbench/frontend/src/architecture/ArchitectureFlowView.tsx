import { Copy, RefreshCw, TriangleAlert, X, Zap } from 'lucide-react'
import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
} from 'react'
import type { DependencyHealthSnapshot } from '../dependency-health'
import { safeObservabilityUrl } from '../foundry-links'
import type { Measurement } from '../performance-stats'
import type { McpCapability, WebSearchCapability } from '../workspace-config'
import { ArchitectureHeaderBar } from './ArchitectureHeaderBar'
import { ArchitectureInspector } from './ArchitectureInspector'
import { ArchitectureRecentRequests } from './ArchitectureRecentRequests'
import { ArchitectureSvgCanvas } from './ArchitectureSvgCanvas'
import { ArchitectureWalkthroughBar } from './ArchitectureWalkthroughBar'
import { RecordedStageStrip } from './RecordedStageStrip'
import './architecture.css'
import './lab-troubleshoot.css'
import {
  DEFAULT_ARCH_MODE,
  DEFAULT_SCENARIO_INDEX,
  LAB_DEFAULT_NODE,
  LAB_LANDSCAPE_CALLOUTS,
  LAB_LANDSCAPE_ROUTES,
  LAB_LAYOUTS,
  LAB_PORTRAIT_CALLOUTS,
  LAB_PORTRAIT_ROUTES,
  LAB_TALL_BUS_ENDPOINTS,
  LAYOUTS,
  getActiveStep,
  getArchConfig,
  getLabEdges,
  getLabNodes,
  getNextSpeed,
  getNextStepIndex,
  getNodesForMode,
  getScenario,
  getStepWaves,
  resolveLabSelectedNode,
  resolveSelectedNode,
  type ArchMode,
  type PlaybackSpeed,
} from './topology'
import {
  buildDiagnosticReport,
  buildLiveHealthOverview,
  diagnoseGuidedWalkthrough,
  diagnoseMeasurement,
  findMeasurementByTarget,
  getGuidedWalkthrough,
  getNodeDiagnostic,
  getRequestsTouchingNode,
  replayNote,
  type SimulatedWalkthrough,
  type SimulatedWalkthroughId,
} from './troubleshooting'
import {
  prefersReducedMotion,
  useArchitectureAnimation,
} from './use-architecture-animation'

export type ArchitectureFlowViewProps = {
  variant?: 'lab' | 'standalone'
  autoRouteEnabled?: boolean
  health?: DependencyHealthSnapshot | null
  mcpConfig?: McpCapability
  webSearchConfig?: WebSearchCapability
  measurements?: Measurement[]
  initialMeasurementId?: string | null
  initialMeasurementSeq?: number
  observabilityUrl?: string | null
  onRefreshHealth?: () => void
  onTryAgent?: () => void
  onCopy?: (
    text: string,
    done?: string,
    failed?: string,
  ) => boolean | Promise<boolean> | void
  theme?: 'light' | 'dark'
  onToggleTheme?: () => void
  repoUrl?: string
}

export function ArchitectureFlowView({
  variant = 'lab',
  autoRouteEnabled,
  health = null,
  mcpConfig,
  webSearchConfig,
  measurements = [],
  initialMeasurementId = null,
  initialMeasurementSeq = 0,
  observabilityUrl = null,
  onRefreshHealth,
  onTryAgent,
  onCopy,
  theme = 'dark',
  onToggleTheme,
  repoUrl = 'https://github.com/michael-rechani/foundry-agent-accelerator',
}: ArchitectureFlowViewProps) {
  const isLab = variant === 'lab'
  const [archMode, setArchMode] = useState<ArchMode>(DEFAULT_ARCH_MODE)
  const effectiveMode: ArchMode = isLab ? 'streamlined' : archMode
  const [scenarioIdx, setScenarioIdx] = useState<number>(DEFAULT_SCENARIO_INDEX)
  const [stepIdx, setStepIdx] = useState<number>(0)
  const [playing, setPlaying] = useState<boolean>(() => !prefersReducedMotion())
  const [speed, setSpeed] = useState<PlaybackSpeed>(1.0)
  const [selectedNode, setSelectedNode] = useState<string>(() =>
    isLab ? LAB_DEFAULT_NODE : getArchConfig(DEFAULT_ARCH_MODE).defaultNode,
  )
  const [selectedMeasurementId, setSelectedMeasurementId] = useState<
    string | null
  >(null)
  const [activeWalkthroughId, setActiveWalkthroughId] =
    useState<SimulatedWalkthroughId | null>(null)
  const [reportCopied, setReportCopied] = useState<boolean>(false)
  // Restarts the recorded-stage strip whenever a request is opened or its wave is replayed.
  const [replaySeq, setReplaySeq] = useState<number>(0)

  const reportTimerRef = useRef<number | null>(null)
  const lastDeepLinkRef = useRef<string | null>(null)

  const cfg = useMemo(() => getArchConfig(effectiveMode), [effectiveMode])
  const nodes = useMemo(
    () => (isLab ? getLabNodes() : getNodesForMode(effectiveMode)),
    [effectiveMode, isLab],
  )
  const visibleEdges = useMemo(
    () => (isLab ? getLabEdges() : cfg.edges),
    [cfg.edges, isLab],
  )
  const edgeMap = useMemo(
    () => Object.fromEntries(visibleEdges.map((e) => [e.id, e])),
    [visibleEdges],
  )
  const scenario = getScenario(effectiveMode, scenarioIdx)
  const step = getActiveStep(effectiveMode, scenarioIdx, stepIdx)

  const safeObsUrl = useMemo(
    () => safeObservabilityUrl(observabilityUrl),
    [observabilityUrl],
  )
  const selectedMeasurement = useMemo(
    () =>
      selectedMeasurementId
        ? (measurements.find((m) => m.id === selectedMeasurementId) ?? null)
        : null,
    [measurements, selectedMeasurementId],
  )
  const activeWalkthrough = useMemo(
    () =>
      isLab && !selectedMeasurement
        ? getGuidedWalkthrough(activeWalkthroughId)
        : null,
    [activeWalkthroughId, isLab, selectedMeasurement],
  )
  const activeMeasurement =
    selectedMeasurement ?? activeWalkthrough?.measurement ?? null
  const isSimulatedTrace = Boolean(
    isLab && !selectedMeasurement && activeWalkthrough,
  )
  const activeDiagnosis = useMemo(() => {
    if (!isLab) return null
    if (selectedMeasurement) {
      return diagnoseMeasurement(selectedMeasurement, effectiveMode)
    }
    if (activeWalkthrough) {
      return diagnoseGuidedWalkthrough(activeWalkthrough, effectiveMode)
    }
    return null
  }, [activeWalkthrough, effectiveMode, isLab, selectedMeasurement])
  const liveOverview = useMemo(
    () =>
      isLab
        ? buildLiveHealthOverview(health, measurements, effectiveMode)
        : null,
    [effectiveMode, health, isLab, measurements],
  )

  const activeEdgeSet = useMemo(() => {
    if (isLab) {
      return new Set(activeDiagnosis ? activeDiagnosis.activeEdges : [])
    }
    return new Set(activeDiagnosis ? activeDiagnosis.activeEdges : step.edges)
  }, [activeDiagnosis, isLab, step.edges])
  const activeNodeSet = useMemo(() => {
    if (isLab) {
      return new Set(activeDiagnosis ? activeDiagnosis.activeNodes : [])
    }
    return new Set(activeDiagnosis ? activeDiagnosis.activeNodes : step.nodes)
  }, [activeDiagnosis, isLab, step.nodes])

  const {
    orient,
    totalPackets,
    pktRate,
    wireLog,
    stageWrapRef,
    packetLayerRef,
    pulseLayerRef,
    registerActivePath,
    pushEdgesToWire,
    replaceWireForMode,
    clearWireLog,
    resetStepTimer,
    scheduleWaves,
    spawnStepWaves,
    clearDynamicLayers,
    startDiagnosisWave,
  } = useArchitectureAnimation({
    variant,
    isLab,
    effectiveMode,
    scenarioIdx,
    stepIdx,
    playing,
    speed,
    cfg,
    nodes,
    edgeMap,
    scenario,
    step,
    activeDiagnosis,
    onAdvanceStep: setStepIdx,
  })

  const layout = isLab ? LAB_LAYOUTS[orient] : LAYOUTS[orient]
  const routes = isLab
    ? orient === 'portrait'
      ? LAB_PORTRAIT_ROUTES
      : LAB_LANDSCAPE_ROUTES
    : orient === 'portrait'
      ? cfg.portraitRoutes
      : cfg.landscapeRoutes
  const callouts = isLab
    ? orient === 'portrait'
      ? LAB_PORTRAIT_CALLOUTS
      : LAB_LANDSCAPE_CALLOUTS
    : orient === 'portrait'
      ? cfg.portraitCallouts
      : cfg.landscapeCallouts
  const tallBusEndpoints = isLab ? LAB_TALL_BUS_ENDPOINTS : cfg.tallBusEndpoints

  const handleSwitchMode = useCallback(
    (nextMode: ArchMode) => {
      if (nextMode === archMode) return
      setArchMode(nextMode)
      setStepIdx(0)
      resetStepTimer()
      const nextDiag =
        isLab && selectedMeasurement
          ? diagnoseMeasurement(selectedMeasurement, nextMode)
          : null
      setSelectedNode((prev) =>
        nextDiag?.faultNodeId
          ? resolveSelectedNode(nextMode, nextDiag.faultNodeId)
          : resolveSelectedNode(nextMode, prev),
      )
      const edgeIds = nextDiag
        ? nextDiag.activeEdges
        : getActiveStep(nextMode, scenarioIdx, 0).edges
      replaceWireForMode(edgeIds, nextMode)
    },
    [
      archMode,
      isLab,
      replaceWireForMode,
      resetStepTimer,
      scenarioIdx,
      selectedMeasurement,
    ],
  )

  const handleSelectScenario = useCallback(
    (idx: number) => {
      setSelectedMeasurementId(null)
      setScenarioIdx(idx)
      setStepIdx(0)
      resetStepTimer()
      clearDynamicLayers()
      const nextStep = getActiveStep(archMode, idx, 0)
      spawnStepWaves(nextStep, true, archMode)
    },
    [archMode, clearDynamicLayers, resetStepTimer, spawnStepWaves],
  )

  const handleStep = useCallback(() => {
    setSelectedMeasurementId(null)
    const nextIdx = getNextStepIndex(archMode, scenarioIdx, stepIdx)
    const nextStep = getActiveStep(archMode, scenarioIdx, nextIdx)
    setStepIdx(nextIdx)
    resetStepTimer()
    clearDynamicLayers()
    spawnStepWaves(nextStep, true, archMode)
  }, [
    archMode,
    clearDynamicLayers,
    resetStepTimer,
    scenarioIdx,
    spawnStepWaves,
    stepIdx,
  ])

  const handleBurst = useCallback(() => {
    if (activeDiagnosis) {
      scheduleWaves(activeDiagnosis.waves, 0)
      pushEdgesToWire(activeDiagnosis.activeEdges, archMode)
      return
    }
    scheduleWaves(getStepWaves(step), 0)
    pushEdgesToWire(step.edges, archMode)
  }, [activeDiagnosis, archMode, pushEdgesToWire, scheduleWaves, step])

  const handleInspectRequest = useCallback(
    (measurement: Measurement) => {
      const diag = diagnoseMeasurement(measurement, effectiveMode)
      setActiveWalkthroughId(null)
      setSelectedMeasurementId(measurement.id)
      setReplaySeq((value) => value + 1)
      setSelectedNode(
        isLab
          ? resolveLabSelectedNode(diag.faultNodeId ?? LAB_DEFAULT_NODE)
          : resolveSelectedNode(
              effectiveMode,
              diag.faultNodeId ??
                (effectiveMode === 'current' ? 'coordinator' : 'workers'),
            ),
      )
      startDiagnosisWave(diag.waves)
      setPlaying(true)
      pushEdgesToWire(diag.activeEdges, effectiveMode, { replace: isLab })
    },
    [effectiveMode, isLab, pushEdgesToWire, startDiagnosisWave],
  )

  const handleSelectWalkthrough = useCallback(
    (walkthrough: SimulatedWalkthrough) => {
      const diag = diagnoseGuidedWalkthrough(walkthrough, effectiveMode)
      setSelectedMeasurementId(null)
      setActiveWalkthroughId(walkthrough.id)
      setSelectedNode(
        resolveLabSelectedNode(diag.faultNodeId ?? LAB_DEFAULT_NODE),
      )
      startDiagnosisWave(diag.waves)
      setPlaying(true)
      pushEdgesToWire(diag.activeEdges, effectiveMode, { replace: true })
    },
    [effectiveMode, pushEdgesToWire, startDiagnosisWave],
  )

  const handleReplayWave = useCallback(() => {
    if (!activeDiagnosis) return
    setReplaySeq((value) => value + 1)
    startDiagnosisWave(activeDiagnosis.waves)
    setPlaying(true)
    pushEdgesToWire(activeDiagnosis.activeEdges, effectiveMode, {
      replace: isLab,
    })
  }, [
    activeDiagnosis,
    effectiveMode,
    isLab,
    pushEdgesToWire,
    startDiagnosisWave,
  ])

  const handleExitLiveTrace = useCallback(() => {
    setSelectedMeasurementId(null)
    setActiveWalkthroughId(null)
    clearDynamicLayers()
    if (isLab) {
      clearWireLog()
      return
    }
    const currentStep = getActiveStep(effectiveMode, scenarioIdx, stepIdx)
    spawnStepWaves(currentStep, false, effectiveMode)
  }, [
    clearDynamicLayers,
    clearWireLog,
    effectiveMode,
    isLab,
    scenarioIdx,
    spawnStepWaves,
    stepIdx,
  ])

  // Direct deep-link to a specific live measurement by id or reference
  useEffect(() => {
    if (!isLab) return
    if (!initialMeasurementId) {
      lastDeepLinkRef.current = null
      return
    }
    const target = findMeasurementByTarget(measurements, initialMeasurementId)
    if (!target) return
    const key = `${initialMeasurementSeq}:${initialMeasurementId}:${target.id}`
    if (lastDeepLinkRef.current === key) return
    lastDeepLinkRef.current = key
    const timer = window.setTimeout(() => {
      handleInspectRequest(target)
    }, 0)
    return () => window.clearTimeout(timer)
  }, [
    handleInspectRequest,
    initialMeasurementId,
    initialMeasurementSeq,
    isLab,
    measurements,
  ])

  useEffect(() => {
    return () => {
      if (reportTimerRef.current !== null) {
        window.clearTimeout(reportTimerRef.current)
      }
    }
  }, [])

  // Global keyboard shortcuts for standalone scenario playback (disabled in live lab mode)
  useEffect(() => {
    if (isLab) return
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || e.altKey) return
      const target = e.target as HTMLElement | null
      const tag = target?.tagName?.toLowerCase() ?? ''
      if (
        tag === 'input' ||
        tag === 'textarea' ||
        tag === 'select' ||
        target?.isContentEditable
      ) {
        return
      }
      const isInteractive =
        tag === 'button' ||
        tag === 'a' ||
        tag === 'summary' ||
        target?.getAttribute('role') === 'button' ||
        target?.getAttribute('role') === 'tab'

      if (e.key === ' ' && !isInteractive) {
        e.preventDefault()
        setPlaying((prev) => !prev)
      } else if (e.key === 'ArrowRight' && !isInteractive) {
        e.preventDefault()
        handleStep()
      } else if (e.key >= '0' && e.key <= '5' && !isInteractive) {
        handleSelectScenario(Number(e.key))
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [handleSelectScenario, handleStep, isLab])

  const handleModeTabKeyDown = (e: ReactKeyboardEvent<HTMLButtonElement>) => {
    if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
      e.preventDefault()
      handleSwitchMode(archMode === 'streamlined' ? 'current' : 'streamlined')
    }
  }

  const inspectedNode =
    nodes[selectedNode] ??
    nodes[isLab ? LAB_DEFAULT_NODE : cfg.defaultNode] ??
    Object.values(nodes)[0]
  const inspectedDiagnostic = useMemo(
    () =>
      liveOverview
        ? getNodeDiagnostic(inspectedNode.id, liveOverview, activeDiagnosis, {
            simulated: isSimulatedTrace,
          })
        : null,
    [activeDiagnosis, inspectedNode.id, isSimulatedTrace, liveOverview],
  )

  const handleCopyDiagnosticReport = useCallback(async () => {
    if (!liveOverview) return
    const report = buildDiagnosticReport({
      mode: isSimulatedTrace
        ? 'simulated-walkthrough'
        : selectedMeasurement
          ? 'live-trace'
          : 'live-health',
      overview: liveOverview,
      health,
      diagnosis: activeDiagnosis,
      measurement: selectedMeasurement,
      walkthrough: activeWalkthrough,
      inspectedNodeName: inspectedNode.name,
      inspectedNodeDiagnostic: inspectedDiagnostic,
    })
    let copied = false
    if (onCopy) {
      const result = await onCopy(
        report,
        'Diagnostic report copied.',
        'Clipboard unavailable. Copy the diagnostic report manually.',
      )
      copied = result !== false
    } else if (typeof navigator !== 'undefined' && navigator.clipboard) {
      try {
        await navigator.clipboard.writeText(report)
        copied = true
      } catch {
        copied = false
      }
    }
    if (!copied) {
      setReportCopied(false)
      return
    }
    setReportCopied(true)
    if (reportTimerRef.current !== null) {
      window.clearTimeout(reportTimerRef.current)
    }
    reportTimerRef.current = window.setTimeout(() => {
      setReportCopied(false)
      reportTimerRef.current = null
    }, 2200)
  }, [
    activeDiagnosis,
    activeWalkthrough,
    health,
    inspectedDiagnostic,
    inspectedNode.name,
    isSimulatedTrace,
    liveOverview,
    onCopy,
    selectedMeasurement,
  ])
  const requestsForInspectedNode = useMemo(
    () =>
      isLab
        ? getRequestsTouchingNode(
            inspectedNode.id,
            measurements,
            effectiveMode,
            4,
          )
        : [],
    [effectiveMode, inspectedNode.id, isLab, measurements],
  )
  const progressKey = `${(stepIdx % scenario.steps.length) + 1}/${scenario.steps.length}`

  return (
    <div
      className={
        variant === 'standalone'
          ? 'arch-explorer is-standalone'
          : 'arch-explorer is-lab'
      }
      data-mode={effectiveMode}
      data-orientation={orient}
    >
      <ArchitectureHeaderBar
        isLab={isLab}
        autoRouteEnabled={autoRouteEnabled}
        health={health}
        liveOverview={liveOverview}
        selectedNode={selectedNode}
        hasActiveDiagnosis={Boolean(activeDiagnosis)}
        reportCopied={reportCopied}
        safeObsUrl={safeObsUrl}
        playing={playing}
        speed={speed}
        theme={theme}
        repoUrl={repoUrl}
        onRefreshHealth={onRefreshHealth}
        onReplayWave={handleReplayWave}
        onCopyDiagnosticReport={handleCopyDiagnosticReport}
        onSelectNode={setSelectedNode}
        onTogglePlay={() => setPlaying((prev) => !prev)}
        onStep={handleStep}
        onCycleSpeed={() => setSpeed((prev) => getNextSpeed(prev))}
        onBurst={handleBurst}
        onToggleTheme={onToggleTheme}
      />

      {isLab && health?.authExpired && (
        <div className="arch-auth-banner" role="status" data-health="warning">
          <div className="arch-auth-banner-copy">
            <TriangleAlert size={14} aria-hidden="true" />
            <span>
              Your Microsoft Entra sign-in session expired. Refresh the page to
              sign in again.
            </span>
          </div>
          <button
            type="button"
            className="arch-btn"
            onClick={() => window.location.reload()}
          >
            <RefreshCw size={12} aria-hidden="true" />
            <span>Refresh</span>
          </button>
        </div>
      )}

      {!isLab && (
        <section
          className="arch-switch"
          aria-label="Architecture pattern comparison"
        >
          <div
            className="arch-seg"
            role="tablist"
            aria-label="Routing architecture"
          >
            <button
              type="button"
              id="arch-tab-streamlined"
              role="tab"
              aria-selected={archMode === 'streamlined'}
              aria-controls="arch-flow-tabpanel"
              className={
                archMode === 'streamlined'
                  ? 'arch-mode-btn is-active'
                  : 'arch-mode-btn'
              }
              onClick={() => handleSwitchMode('streamlined')}
              onKeyDown={handleModeTabKeyDown}
            >
              <Zap size={12} aria-hidden="true" />
              <span>Default: App Router → Direct</span>
            </button>
            <button
              type="button"
              id="arch-tab-current"
              role="tab"
              aria-selected={archMode === 'current'}
              aria-controls="arch-flow-tabpanel"
              className={
                archMode === 'current'
                  ? 'arch-mode-btn is-current is-active'
                  : 'arch-mode-btn is-current'
              }
              onClick={() => handleSwitchMode('current')}
              onKeyDown={handleModeTabKeyDown}
            >
              <span>Reference: Coordinator → Specialists</span>
            </button>
          </div>
          <div className="arch-delta" aria-label="Architecture trade-offs">
            {cfg.deltaChips.map((chip) => (
              <span
                key={chip.text}
                className={
                  chip.tone === 'good'
                    ? 'arch-delta-chip is-good'
                    : chip.tone === 'warn'
                      ? 'arch-delta-chip is-warn'
                      : 'arch-delta-chip'
                }
              >
                {chip.text}
              </span>
            ))}
          </div>
        </section>
      )}

      {!isLab && (
        <nav
          className="arch-scenario-bar"
          aria-label="Infrastructure traffic scenarios"
        >
          {cfg.scenarios.map((sc, idx) => (
            <button
              key={sc.id}
              type="button"
              data-tone={sc.tone}
              aria-pressed={!activeDiagnosis && idx === scenarioIdx}
              className={
                !activeDiagnosis && idx === scenarioIdx
                  ? 'arch-pill is-active'
                  : 'arch-pill'
              }
              onClick={() => handleSelectScenario(idx)}
            >
              <span className="arch-swatch" aria-hidden="true" />
              <span>{sc.label}</span>
            </button>
          ))}
        </nav>
      )}

      {activeDiagnosis ? (
        <section
          className={
            isSimulatedTrace
              ? 'arch-hud is-live-trace is-simulated'
              : 'arch-hud is-live-trace'
          }
          data-health={activeDiagnosis.status}
          aria-live="polite"
        >
          <div className="arch-hud-row">
            <div className="arch-hud-title">
              <span
                className="arch-hop-badge is-live"
                data-health={activeDiagnosis.status}
              >
                {activeDiagnosis.badge}
              </span>
              {isSimulatedTrace && (
                <span className="arch-sim-badge is-inline">
                  Guided walkthrough
                </span>
              )}
              <span>{activeDiagnosis.headline}</span>
            </div>
            <div className="arch-trace-hud-actions">
              {!isSimulatedTrace && activeDiagnosis.reference && onCopy && (
                <button
                  type="button"
                  className="arch-btn"
                  title={`Copy Reference ID: ${activeDiagnosis.reference}`}
                  onClick={() =>
                    void onCopy(
                      activeDiagnosis.reference!,
                      'Reference ID copied.',
                      'Clipboard unavailable. Copy the reference ID manually.',
                    )
                  }
                >
                  <Copy size={12} aria-hidden="true" />
                  <span>Copy ref</span>
                </button>
              )}
              <button
                type="button"
                className="arch-btn"
                onClick={handleExitLiveTrace}
              >
                <X size={12} aria-hidden="true" />
                <span>Exit trace</span>
              </button>
            </div>
          </div>
          <p className="arch-hud-desc">
            {activeDiagnosis.detail}
            {!isSimulatedTrace && activeDiagnosis.reference
              ? ` · Ref: ${activeDiagnosis.reference}`
              : ''}
          </p>
          {!isSimulatedTrace && selectedMeasurement && (
            <>
              <p className="arch-hud-replay">
                {replayNote(selectedMeasurement)}
              </p>
              <RecordedStageStrip
                key={`${selectedMeasurement.id}:${replaySeq}`}
                measurement={selectedMeasurement}
              />
            </>
          )}
        </section>
      ) : !isLab ? (
        <section
          className="arch-hud"
          data-tone={scenario.tone}
          aria-live="polite"
        >
          <div className="arch-hud-row">
            <div className="arch-hud-title">
              <span className="arch-hop-badge">{step.badge}</span>
              <span>{scenario.title}</span>
            </div>
            <span className="arch-hud-meta">{step.proto}</span>
          </div>
          <p className="arch-hud-desc">{step.desc}</p>
          <div className="arch-progress-track" aria-hidden="true">
            <div className="arch-progress-fill" data-progress={progressKey} />
          </div>
        </section>
      ) : null}

      <div
        id={isLab ? undefined : 'arch-flow-tabpanel'}
        role={isLab ? undefined : 'tabpanel'}
        aria-labelledby={
          isLab
            ? undefined
            : archMode === 'streamlined'
              ? 'arch-tab-streamlined'
              : 'arch-tab-current'
        }
        className="arch-workspace"
      >
        <ArchitectureSvgCanvas
          isLab={isLab}
          effectiveMode={effectiveMode}
          orient={orient}
          cfg={cfg}
          layout={layout}
          nodes={nodes}
          visibleEdges={visibleEdges}
          routes={routes}
          callouts={callouts}
          tallBusEndpoints={tallBusEndpoints}
          scenario={scenario}
          activeDiagnosis={activeDiagnosis}
          liveOverview={liveOverview}
          health={health}
          activeEdgeSet={activeEdgeSet}
          activeNodeSet={activeNodeSet}
          selectedNode={selectedNode}
          stageWrapRef={stageWrapRef}
          pulseLayerRef={pulseLayerRef}
          packetLayerRef={packetLayerRef}
          walkthroughSlot={
            isLab ? (
              <ArchitectureWalkthroughBar
                isSimulatedTrace={isSimulatedTrace}
                activeWalkthrough={activeWalkthrough}
                onSelectWalkthrough={handleSelectWalkthrough}
                onExitWalkthrough={handleExitLiveTrace}
              />
            ) : undefined
          }
          onRegisterActivePath={registerActivePath}
          onSelectNode={setSelectedNode}
        />

        <aside className="arch-side-col" aria-label="Telemetry and inspector">
          {isLab ? (
            <ArchitectureRecentRequests
              measurements={measurements}
              effectiveMode={effectiveMode}
              selectedMeasurementId={selectedMeasurementId}
              onInspectRequest={handleInspectRequest}
              onTryAgent={onTryAgent}
            />
          ) : (
            <section
              className="arch-panel"
              aria-label="Animated traffic, illustrative"
            >
              <div className="arch-panel-head">
                <h2 className="arch-panel-title">Animated Traffic</h2>
                <span className="arch-orient-tag">
                  Illustrative · {pktRate} pkt/s
                </span>
              </div>
              <p className="arch-panel-note">
                Counted from this page’s animation, not measured from a
                deployment.
              </p>
              <div className="arch-stat-strip">
                <div className="arch-stat-box">
                  <div
                    className="arch-stat-num"
                    data-testid="arch-stat-packets"
                  >
                    {totalPackets}
                  </div>
                  <div className="arch-stat-lbl">Packets</div>
                </div>
                <div className="arch-stat-box">
                  <div className="arch-stat-num" data-testid="arch-stat-hops">
                    {cfg.hops}
                  </div>
                  <div className="arch-stat-lbl">{cfg.hopsLabel}</div>
                </div>
                <div className="arch-stat-box">
                  <div
                    className="arch-stat-num"
                    data-testid="arch-stat-evidence"
                  >
                    {cfg.evidenceTx}
                  </div>
                  <div className="arch-stat-lbl">Evidence Tx</div>
                </div>
              </div>
            </section>
          )}

          <ArchitectureInspector
            isLab={isLab}
            inspectedNode={inspectedNode}
            inspectedDiagnostic={inspectedDiagnostic}
            mcpConfig={mcpConfig}
            webSearchConfig={webSearchConfig}
            activeDiagnosis={activeDiagnosis}
            activeMeasurement={activeMeasurement}
            activeWalkthrough={activeWalkthrough}
            isSimulatedTrace={isSimulatedTrace}
            requestsForInspectedNode={requestsForInspectedNode}
            selectedMeasurementId={selectedMeasurementId}
            onInspectRequest={handleInspectRequest}
          />

          {(!isLab || activeDiagnosis) && (
            <section
              className="arch-panel"
              aria-label={
                activeDiagnosis ? 'Traced request hops' : 'Example flow steps'
              }
            >
              <div className="arch-panel-head">
                <h2 className="arch-panel-title">
                  {activeDiagnosis
                    ? 'Traced Request Hops'
                    : 'Example Flow Steps'}
                </h2>
                <span className="arch-orient-tag">
                  {isSimulatedTrace
                    ? 'Guided walkthrough'
                    : activeDiagnosis
                      ? 'Inferred path'
                      : 'Illustrative'}
                </span>
              </div>
              <div
                className="arch-wire-log"
                role="log"
                aria-live="off"
                aria-label="Recent traffic hops"
              >
                {wireLog.map((item) => (
                  <div key={item.id} className="arch-wire-item">
                    <span
                      className="arch-wire-dot"
                      data-tone={item.tone}
                      aria-hidden="true"
                    />
                    <div>
                      <div className="arch-wire-mono">{item.hop}</div>
                      <div className="arch-wire-sub">
                        {item.ts} · {item.proto}
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </section>
          )}
        </aside>
      </div>
    </div>
  )
}
