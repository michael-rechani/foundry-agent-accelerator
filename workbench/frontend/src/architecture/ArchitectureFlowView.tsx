import {
  Check,
  CheckCircle2,
  ChevronDown,
  Copy,
  ExternalLink,
  FileText,
  MessageSquare,
  Moon,
  Pause,
  Play,
  RefreshCw,
  RotateCcw,
  SkipForward,
  Sun,
  TriangleAlert,
  X,
  Zap,
} from 'lucide-react'
import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
} from 'react'
import {
  effectiveCheckedAtMs,
  type DependencyHealthSnapshot,
} from '../dependency-health'
import { safeObservabilityUrl } from '../foundry-links'
import {
  formatTurnTimings,
  slowestSpecialist,
  type Measurement,
} from '../performance-stats'
import './architecture.css'
import { AZURE_ICONS } from './icons'
import {
  DEFAULT_ARCH_MODE,
  DEFAULT_SCENARIO_INDEX,
  LAB_DEFAULT_NODE,
  LAB_LANDSCAPE_CALLOUTS,
  LAB_LANDSCAPE_ROUTES,
  LAB_LAYOUTS,
  LAB_PE_COMPACT_CHIPS,
  LAB_PORTRAIT_CALLOUTS,
  LAB_PORTRAIT_ROUTES,
  LAB_TALL_BUS_ENDPOINTS,
  LAYOUTS,
  PE_COMPACT_CHIPS,
  getActiveStep,
  getArchConfig,
  getLabEdges,
  getLabNodes,
  getNextSpeed,
  getNextStepIndex,
  getNodesForMode,
  getOrientationForWidth,
  getScenario,
  getStepWaves,
  resolveLabSelectedNode,
  resolveSelectedNode,
  type ArchMode,
  type EdgeDef,
  type FlowTone,
  type Orientation,
  type PlaybackSpeed,
  type ScenarioStep,
} from './topology'
import {
  GUIDED_WALKTHROUGHS,
  SLOW_TRIAGE_MS,
  buildDiagnosticReport,
  buildLiveHealthOverview,
  diagnoseGuidedWalkthrough,
  diagnoseMeasurement,
  findMeasurementByTarget,
  getGuidedWalkthrough,
  getNodeDiagnostic,
  getNodeProbeLatencyMs,
  getRequestsTouchingNode,
  isFoundryAgentSlow,
  isIssueMeasurement,
  type SimulatedWalkthrough,
  type SimulatedWalkthroughId,
} from './troubleshooting'

const SVG_NS = 'http://www.w3.org/2000/svg'
const FLOW_TONES: readonly FlowTone[] = [
  'edge',
  'comms',
  'ai',
  'data',
  'ops',
  'dns',
]
const PACKET_PX_PER_SEC = 145
const MIN_HOP_DURATION_SEC = 0.42
const MAX_HOP_DURATION_SEC = 2.3
const TAIL1_PX = 7
const TAIL2_PX = 14
const MIN_STEP_DWELL_SEC = 3.6

function computeEdgeDurationSec(pathLength: number): number {
  return Math.min(
    MAX_HOP_DURATION_SEC,
    Math.max(MIN_HOP_DURATION_SEC, pathLength / PACKET_PX_PER_SEC),
  )
}

type WireEntry = {
  id: number
  ts: string
  tone: FlowTone
  hop: string
  proto: string
}

type PacketState = {
  edgeId: string
  path: SVGPathElement
  len: number
  tone: FlowTone
  t: number
  delaySec: number
  durationSec: number
  el: SVGGElement
  head: SVGCircleElement
  tail1: SVGCircleElement
  tail2: SVGCircleElement
}

function prefersReducedMotion(): boolean {
  if (typeof window === 'undefined' || !window.matchMedia) return false
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

function createSvgElement<K extends keyof SVGElementTagNameMap>(
  tag: K,
  attrs: Record<string, string>,
): SVGElementTagNameMap[K] {
  const el = document.createElementNS(SVG_NS, tag)
  for (const [k, v] of Object.entries(attrs)) {
    el.setAttribute(k, v)
  }
  return el
}

function buildWireEntries(
  edges: EdgeDef[],
  nodes: Record<string, { name: string }>,
  nextIdRef: { current: number },
): WireEntry[] {
  const ts = new Date().toTimeString().slice(0, 8)
  const items: WireEntry[] = []
  for (const edge of edges) {
    const fromName = nodes[edge.from]?.name ?? edge.from
    const toName = nodes[edge.to]?.name ?? edge.to
    nextIdRef.current += 1
    items.unshift({
      id: nextIdRef.current,
      ts,
      tone: edge.tone,
      hop: `${fromName} → ${toName}`,
      proto: edge.proto,
    })
  }
  return items
}

function computePeChipPositions(
  boxW: number,
  chips: readonly {
    label: string
    tone: FlowTone
    width: number
    edges: readonly string[]
  }[],
  gap: number,
) {
  const totalW =
    chips.reduce((sum, chip) => sum + chip.width, 0) + (chips.length - 1) * gap
  const startX = (boxW - totalW) / 2
  const positions: Array<(typeof chips)[number] & { x: number }> = []
  let offset = startX
  for (const chip of chips) {
    positions.push({ ...chip, x: offset })
    offset += chip.width + gap
  }
  return positions
}

const PE_CHIP_POSITIONS = computePeChipPositions(
  LAYOUTS.portrait.nodes.pebus.w,
  PE_COMPACT_CHIPS,
  5,
)
const LAB_PE_CHIP_POSITIONS = computePeChipPositions(
  LAB_LAYOUTS.portrait.nodes.pebus.w,
  LAB_PE_COMPACT_CHIPS,
  10,
)

function buildInitialWireEntries(): WireEntry[] {
  const initialCfg = getArchConfig(DEFAULT_ARCH_MODE)
  const initialNodes = getNodesForMode(DEFAULT_ARCH_MODE)
  const initialStep = getActiveStep(
    DEFAULT_ARCH_MODE,
    DEFAULT_SCENARIO_INDEX,
    0,
  )
  const edgeMap = Object.fromEntries(initialCfg.edges.map((e) => [e.id, e]))
  const stepEdges = initialStep.edges
    .map((id) => edgeMap[id])
    .filter((e): e is EdgeDef => Boolean(e))
  const counter = { current: 0 }
  return buildWireEntries(stepEdges, initialNodes, counter).slice(0, 10)
}

export type ArchitectureFlowViewProps = {
  variant?: 'lab' | 'standalone'
  autoRouteEnabled?: boolean
  health?: DependencyHealthSnapshot | null
  measurements?: Measurement[]
  initialMeasurementId?: string | null
  initialMeasurementSeq?: number
  observabilityUrl?: string | null
  onRefreshHealth?: () => void
  onTryAgent?: () => void
  onCopy?: (text: string, done?: string) => void
  theme?: 'light' | 'dark'
  onToggleTheme?: () => void
  repoUrl?: string
}

function formatCheckedTime(value: number): string {
  return new Date(value).toLocaleTimeString([], {
    hour: '2-digit',
    minute: '2-digit',
  })
}

export function ArchitectureFlowView({
  variant = 'lab',
  autoRouteEnabled,
  health = null,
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
  const [orient, setOrient] = useState<Orientation>('landscape')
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
  const [specsOverride, setSpecsOverride] = useState<{
    key: string
    open: boolean
  } | null>(null)
  const [totalPackets, setTotalPackets] = useState<number>(0)
  const [pktRate, setPktRate] = useState<string>('0.0')

  const reportTimerRef = useRef<number | null>(null)
  const lastDeepLinkRef = useRef<string | null>(null)

  const wireIdRef = useRef<number>(100)
  const [wireLog, setWireLog] = useState<WireEntry[]>(() =>
    isLab ? [] : buildInitialWireEntries(),
  )

  const stageWrapRef = useRef<HTMLDivElement | null>(null)
  const packetLayerRef = useRef<SVGGElement | null>(null)
  const pulseLayerRef = useRef<SVGGElement | null>(null)
  const activePathRefs = useRef<Map<string, SVGPathElement>>(new Map())

  const packetsRef = useRef<PacketState[]>([])
  const pktWindowRef = useRef<number[]>([])
  const totalPacketsRef = useRef<number>(0)
  const stepTimerRef = useRef<number>(0)
  const stepDurationSecRef = useRef<number>(MIN_STEP_DWELL_SEC)
  const spawnTimerRef = useRef<number>(0)
  const waveReplaySecRef = useRef<number>(2.4)
  const lastUiSyncRef = useRef<number>(0)
  const arrivalIdsRef = useRef<Set<number>>(new Set())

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
  const compactChips = isLab ? LAB_PE_CHIP_POSITIONS : PE_CHIP_POSITIONS
  const scenario = getScenario(effectiveMode, scenarioIdx)
  const step = getActiveStep(effectiveMode, scenarioIdx, stepIdx)

  const safeObsUrl = useMemo(
    () => safeObservabilityUrl(observabilityUrl),
    [observabilityUrl],
  )
  const recentRequests = useMemo(
    () => [...measurements].reverse().slice(0, 6),
    [measurements],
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

  const liveStateRef = useRef({
    isLab,
    archMode: effectiveMode,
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
  })
  useEffect(() => {
    liveStateRef.current = {
      isLab,
      archMode: effectiveMode,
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
    }
  })

  const pushEdgesToWire = useCallback(
    (
      edgeIds: string[],
      modeForLookup?: ArchMode,
      options?: { replace?: boolean },
    ) => {
      const targetMode = modeForLookup ?? liveStateRef.current.archMode
      const targetNodes = liveStateRef.current.isLab
        ? getLabNodes()
        : getNodesForMode(targetMode)
      const targetEdges = liveStateRef.current.isLab
        ? getLabEdges()
        : getArchConfig(targetMode).edges
      const map = Object.fromEntries(targetEdges.map((e) => [e.id, e]))
      const list = edgeIds
        .map((id) => map[id])
        .filter((e): e is EdgeDef => Boolean(e))
      if (!list.length) return
      const fresh = buildWireEntries(list, targetNodes, wireIdRef)
      if (options?.replace) {
        setWireLog(fresh.slice(0, 12))
      } else {
        setWireLog((prev) => [...fresh, ...prev].slice(0, 10))
      }
    },
    [],
  )

  const measureEdgeDuration = useCallback((edgeId: string): number => {
    const pathEl = activePathRefs.current.get(edgeId)
    if (!pathEl || typeof pathEl.getTotalLength !== 'function') {
      return 1.0
    }
    const len = pathEl.getTotalLength()
    if (!len || len < 2) return MIN_HOP_DURATION_SEC
    return computeEdgeDurationSec(len)
  }, [])

  const spawnPacketOnEdge = useCallback((edgeId: string, delaySec = 0) => {
    const packetLayer = packetLayerRef.current
    const pathEl = activePathRefs.current.get(edgeId)
    const edge = liveStateRef.current.edgeMap[edgeId]
    if (!packetLayer || !pathEl || !edge) return
    if (typeof pathEl.getTotalLength !== 'function') return
    const len = pathEl.getTotalLength()
    if (!len || len < 2) return

    const startPt = pathEl.getPointAtLength(0)
    const sx = startPt.x.toFixed(1)
    const sy = startPt.y.toFixed(1)

    const group = createSvgElement('g', {
      filter: 'url(#arch-pkt-glow)',
      'data-tone': edge.tone,
      opacity: '0',
    })
    const tail2 = createSvgElement('circle', {
      class: 'arch-pkt-tail',
      cx: sx,
      cy: sy,
      r: '2.3',
      opacity: '0.3',
    })
    const tail1 = createSvgElement('circle', {
      class: 'arch-pkt-tail',
      cx: sx,
      cy: sy,
      r: '3.2',
      opacity: '0.6',
    })
    const head = createSvgElement('circle', {
      class: 'arch-pkt-head',
      cx: sx,
      cy: sy,
      r: '4.4',
    })
    group.appendChild(tail2)
    group.appendChild(tail1)
    group.appendChild(head)
    packetLayer.appendChild(group)

    const durationSec = computeEdgeDurationSec(len)
    packetsRef.current.push({
      edgeId,
      path: pathEl,
      len,
      tone: edge.tone,
      t: 0,
      delaySec,
      durationSec,
      el: group,
      head,
      tail1,
      tail2,
    })
  }, [])

  const scheduleWaves = useCallback(
    (waves: string[][], initialDelaySec = 0): number => {
      let cursorSec = initialDelaySec
      for (const wave of waves) {
        let maxWaveDur = 0
        for (const edgeId of wave) {
          const dur = measureEdgeDuration(edgeId)
          if (dur > maxWaveDur) maxWaveDur = dur
          spawnPacketOnEdge(edgeId, cursorSec)
        }
        cursorSec += maxWaveDur
      }
      return cursorSec - initialDelaySec
    },
    [measureEdgeDuration, spawnPacketOnEdge],
  )

  const spawnArrivalRing = useCallback(
    (x: number, y: number, tone: FlowTone) => {
      const pulseLayer = pulseLayerRef.current
      if (!pulseLayer) return
      const ring = createSvgElement('circle', {
        class: 'arch-pulse-ring',
        'data-tone': tone,
        cx: x.toFixed(1),
        cy: y.toFixed(1),
        r: '4',
        opacity: '0.9',
      })
      pulseLayer.appendChild(ring)
      const start = performance.now()
      let rafId = 0
      const grow = (now: number) => {
        arrivalIdsRef.current.delete(rafId)
        if (!ring.isConnected) return
        const p = (now - start) / 620
        if (p >= 1) {
          ring.remove()
          return
        }
        ring.setAttribute('r', (4 + p * 18).toFixed(1))
        ring.setAttribute('opacity', (0.9 * (1 - p)).toFixed(2))
        rafId = window.requestAnimationFrame(grow)
        arrivalIdsRef.current.add(rafId)
      }
      rafId = window.requestAnimationFrame(grow)
      arrivalIdsRef.current.add(rafId)
    },
    [],
  )

  const spawnStepWaves = useCallback(
    (
      targetStep: ScenarioStep,
      logToWire: boolean,
      modeForLookup?: ArchMode,
    ) => {
      const waves = getStepWaves(targetStep)
      const totalWaveSec = scheduleWaves(waves, 0)
      const replayEverySec = Math.max(1.35, totalWaveSec + 0.55)
      waveReplaySecRef.current = replayEverySec
      stepDurationSecRef.current = Math.max(
        MIN_STEP_DWELL_SEC,
        totalWaveSec + 0.55,
      )
      spawnTimerRef.current = 0
      if (logToWire) {
        pushEdgesToWire(targetStep.edges, modeForLookup)
      }
    },
    [pushEdgesToWire, scheduleWaves],
  )

  const clearDynamicLayers = useCallback(() => {
    packetsRef.current = []
    if (packetLayerRef.current) {
      packetLayerRef.current.replaceChildren()
    }
    if (pulseLayerRef.current) {
      pulseLayerRef.current.replaceChildren()
    }
    for (const id of arrivalIdsRef.current) {
      window.cancelAnimationFrame(id)
    }
    arrivalIdsRef.current.clear()
  }, [])

  // Responsive orientation switching (Standalone: Landscape >= 720px; Lab compact 9-node path: Landscape >= 560px)
  useEffect(() => {
    const el = stageWrapRef.current
    if (!el) return
    const syncOrientation = (width: number) => {
      if (width <= 0) return
      const desired = getOrientationForWidth(width, variant)
      setOrient((prev) => (prev === desired ? prev : desired))
    }
    syncOrientation(el.getBoundingClientRect().width)
    if (typeof ResizeObserver === 'undefined') return
    const ro = new ResizeObserver((entries) => {
      const width = entries[0]?.contentRect.width ?? 0
      syncOrientation(width)
    })
    ro.observe(el)
    return () => ro.disconnect()
  }, [variant])

  // Reset moving packets whenever the SVG route geometry changes
  useEffect(() => {
    clearDynamicLayers()
    const diag = liveStateRef.current.activeDiagnosis
    if (diag) {
      const totalSec = scheduleWaves(diag.waves, 0)
      waveReplaySecRef.current = Math.max(1.8, totalSec + 0.7)
      spawnTimerRef.current = 0
    } else if (!liveStateRef.current.isLab) {
      const currentStep = liveStateRef.current.step
      spawnStepWaves(currentStep, false)
    }
    return () => clearDynamicLayers()
  }, [
    effectiveMode,
    isLab,
    orient,
    clearDynamicLayers,
    scheduleWaves,
    spawnStepWaves,
  ])

  // Animation loop (standalone runs scripted scenarios; lab animates only active traced requests)
  useEffect(() => {
    let rafId = 0
    let lastTick = performance.now()
    const tick = (now: number) => {
      const dt = Math.min(0.05, Math.max(0, (now - lastTick) / 1000))
      lastTick = now
      const cur = liveStateRef.current
      const shouldAnimate = cur.isLab
        ? Boolean(cur.activeDiagnosis) && cur.playing
        : cur.playing

      if (shouldAnimate) {
        const scaledDt = dt * (cur.isLab ? 1.0 : cur.speed)
        stepTimerRef.current += scaledDt
        spawnTimerRef.current += scaledDt

        if (cur.activeDiagnosis) {
          if (spawnTimerRef.current >= waveReplaySecRef.current) {
            spawnTimerRef.current = 0
            scheduleWaves(cur.activeDiagnosis.waves, 0)
          }
        } else if (!cur.isLab) {
          if (
            spawnTimerRef.current >= waveReplaySecRef.current &&
            stepTimerRef.current < stepDurationSecRef.current - 0.35
          ) {
            spawnTimerRef.current = 0
            scheduleWaves(getStepWaves(cur.step), 0)
          }

          if (stepTimerRef.current >= stepDurationSecRef.current) {
            stepTimerRef.current = 0
            const nextIdx = getNextStepIndex(
              cur.archMode,
              cur.scenarioIdx,
              cur.stepIdx,
            )
            const nextStep = getActiveStep(
              cur.archMode,
              cur.scenarioIdx,
              nextIdx,
            )
            setStepIdx(nextIdx)
            spawnStepWaves(nextStep, true, cur.archMode)
          }
        }

        const alive: PacketState[] = []
        let arrived = false
        for (const p of packetsRef.current) {
          if (p.delaySec > 0) {
            p.delaySec -= scaledDt
            if (p.delaySec > 0) {
              p.el.setAttribute('opacity', '0')
              alive.push(p)
              continue
            }
            p.t = Math.min(1, -p.delaySec / p.durationSec)
            p.delaySec = 0
          } else {
            p.t += scaledDt / p.durationSec
          }
          if (p.t >= 1) {
            const endPt = p.path.getPointAtLength(p.len)
            spawnArrivalRing(endPt.x, endPt.y, p.tone)
            p.el.remove()
            totalPacketsRef.current += 1
            pktWindowRef.current.push(now)
            arrived = true
            continue
          }
          p.el.setAttribute('opacity', '1')
          const dist = p.t * p.len
          const gap1 = Math.min(TAIL1_PX, p.len * 0.28)
          const gap2 = Math.min(TAIL2_PX, p.len * 0.56)
          const pt = p.path.getPointAtLength(dist)
          const t1 = p.path.getPointAtLength(Math.max(0, dist - gap1))
          const t2 = p.path.getPointAtLength(Math.max(0, dist - gap2))
          p.head.setAttribute('cx', pt.x.toFixed(1))
          p.head.setAttribute('cy', pt.y.toFixed(1))
          p.tail1.setAttribute('cx', t1.x.toFixed(1))
          p.tail1.setAttribute('cy', t1.y.toFixed(1))
          p.tail2.setAttribute('cx', t2.x.toFixed(1))
          p.tail2.setAttribute('cy', t2.y.toFixed(1))
          alive.push(p)
        }
        packetsRef.current = alive

        pktWindowRef.current = pktWindowRef.current.filter(
          (ts) => now - ts < 3000,
        )
        if (arrived || now - lastUiSyncRef.current >= 250) {
          lastUiSyncRef.current = now
          setTotalPackets(totalPacketsRef.current)
          setPktRate((pktWindowRef.current.length / 3).toFixed(1))
        }
      }

      rafId = window.requestAnimationFrame(tick)
    }

    rafId = window.requestAnimationFrame(tick)
    return () => {
      window.cancelAnimationFrame(rafId)
      clearDynamicLayers()
    }
  }, [clearDynamicLayers, scheduleWaves, spawnArrivalRing, spawnStepWaves])

  const handleSwitchMode = useCallback(
    (nextMode: ArchMode) => {
      if (nextMode === archMode) return
      setArchMode(nextMode)
      setStepIdx(0)
      stepTimerRef.current = 0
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
      const nextCfg = getArchConfig(nextMode)
      const nextNodes = getNodesForMode(nextMode)
      const map = Object.fromEntries(nextCfg.edges.map((e) => [e.id, e]))
      const list = edgeIds
        .map((id) => map[id])
        .filter((e): e is EdgeDef => Boolean(e))
      setWireLog(buildWireEntries(list, nextNodes, wireIdRef).slice(0, 10))
    },
    [archMode, isLab, scenarioIdx, selectedMeasurement],
  )

  const handleSelectScenario = useCallback(
    (idx: number) => {
      setSelectedMeasurementId(null)
      setScenarioIdx(idx)
      setStepIdx(0)
      stepTimerRef.current = 0
      clearDynamicLayers()
      const nextStep = getActiveStep(archMode, idx, 0)
      spawnStepWaves(nextStep, true, archMode)
    },
    [archMode, clearDynamicLayers, spawnStepWaves],
  )

  const handleStep = useCallback(() => {
    setSelectedMeasurementId(null)
    const nextIdx = getNextStepIndex(archMode, scenarioIdx, stepIdx)
    const nextStep = getActiveStep(archMode, scenarioIdx, nextIdx)
    setStepIdx(nextIdx)
    stepTimerRef.current = 0
    clearDynamicLayers()
    spawnStepWaves(nextStep, true, archMode)
  }, [archMode, clearDynamicLayers, scenarioIdx, spawnStepWaves, stepIdx])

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
      setSelectedNode(
        isLab
          ? resolveLabSelectedNode(diag.faultNodeId ?? LAB_DEFAULT_NODE)
          : resolveSelectedNode(
              effectiveMode,
              diag.faultNodeId ??
                (effectiveMode === 'current' ? 'coordinator' : 'workers'),
            ),
      )
      clearDynamicLayers()
      const waveSec = scheduleWaves(diag.waves, 0)
      waveReplaySecRef.current = Math.max(1.8, waveSec + 0.7)
      spawnTimerRef.current = 0
      setPlaying(true)
      pushEdgesToWire(diag.activeEdges, effectiveMode, { replace: isLab })
    },
    [clearDynamicLayers, effectiveMode, isLab, pushEdgesToWire, scheduleWaves],
  )

  const handleSelectWalkthrough = useCallback(
    (walkthrough: SimulatedWalkthrough) => {
      const diag = diagnoseGuidedWalkthrough(walkthrough, effectiveMode)
      setSelectedMeasurementId(null)
      setActiveWalkthroughId(walkthrough.id)
      setSelectedNode(
        resolveLabSelectedNode(diag.faultNodeId ?? LAB_DEFAULT_NODE),
      )
      clearDynamicLayers()
      const waveSec = scheduleWaves(diag.waves, 0)
      waveReplaySecRef.current = Math.max(1.8, waveSec + 0.7)
      spawnTimerRef.current = 0
      setPlaying(true)
      pushEdgesToWire(diag.activeEdges, effectiveMode, { replace: true })
    },
    [clearDynamicLayers, effectiveMode, pushEdgesToWire, scheduleWaves],
  )

  const handleReplayWave = useCallback(() => {
    if (!activeDiagnosis) return
    clearDynamicLayers()
    const waveSec = scheduleWaves(activeDiagnosis.waves, 0)
    waveReplaySecRef.current = Math.max(1.8, waveSec + 0.7)
    spawnTimerRef.current = 0
    setPlaying(true)
    pushEdgesToWire(activeDiagnosis.activeEdges, effectiveMode, {
      replace: isLab,
    })
  }, [
    activeDiagnosis,
    clearDynamicLayers,
    effectiveMode,
    isLab,
    pushEdgesToWire,
    scheduleWaves,
  ])

  const handleExitLiveTrace = useCallback(() => {
    setSelectedMeasurementId(null)
    setActiveWalkthroughId(null)
    clearDynamicLayers()
    if (isLab) {
      setWireLog([])
      return
    }
    const currentStep = getActiveStep(effectiveMode, scenarioIdx, stepIdx)
    spawnStepWaves(currentStep, false, effectiveMode)
  }, [
    clearDynamicLayers,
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
  const hasActionableDiagnostic = Boolean(
    activeDiagnosis ||
    inspectedDiagnostic?.status === 'error' ||
    inspectedDiagnostic?.status === 'warning',
  )
  const specsContextKey = `${inspectedNode.id}:${hasActionableDiagnostic ? '1' : '0'}:${activeMeasurement?.id ?? ''}`
  const specsOpen =
    specsOverride?.key === specsContextKey
      ? specsOverride.open
      : !hasActionableDiagnostic

  const handleCopyDiagnosticReport = useCallback(() => {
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
    if (onCopy) {
      onCopy(report, 'Diagnostic report copied.')
    } else if (typeof navigator !== 'undefined' && navigator.clipboard) {
      void navigator.clipboard.writeText(report).catch(() => {})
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
  const isCompact = orient === 'portrait'
  const issueCountThisTab = useMemo(
    () => measurements.filter(isIssueMeasurement).length,
    [measurements],
  )
  const avgLatencyMs = useMemo(() => {
    if (!measurements.length) return null
    const sum = measurements.reduce((acc, item) => acc + item.duration, 0)
    return sum / measurements.length
  }, [measurements])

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
      <header className={isLab ? 'arch-topbar is-lab-bar' : 'arch-topbar'}>
        {isLab ? (
          <>
            <div className="arch-lab-bar-lead">
              <h1 className="arch-brand-title">Live Troubleshooting Map</h1>
              {autoRouteEnabled !== undefined && (
                <span
                  className={
                    autoRouteEnabled
                      ? 'arch-lab-status is-auto'
                      : 'arch-lab-status'
                  }
                  title="Live routing pattern active in this Lab instance."
                >
                  {autoRouteEnabled
                    ? 'Auto-Route active in this Lab'
                    : 'Coordinator mode in this Lab'}
                </span>
              )}
              {effectiveCheckedAtMs(health) ? (
                <span className="arch-live-time">
                  Checked {formatCheckedTime(effectiveCheckedAtMs(health)!)}
                  {health?.data?.probedLive ? ' · live' : ''}
                </span>
              ) : null}
            </div>
            <div
              className="arch-controls"
              role="toolbar"
              aria-label="Troubleshooting actions"
            >
              {onRefreshHealth && (
                <button
                  type="button"
                  className="arch-btn"
                  disabled={health?.loading === true}
                  onClick={onRefreshHealth}
                >
                  <RefreshCw size={12} aria-hidden="true" />
                  <span>
                    {health?.loading ? 'Checking...' : 'Run live check'}
                  </span>
                </button>
              )}
              {activeDiagnosis && (
                <button
                  type="button"
                  className="arch-btn arch-btn-replay"
                  title="Replay animated packet wave across traced hops"
                  onClick={handleReplayWave}
                >
                  <RotateCcw size={12} aria-hidden="true" />
                  <span>Replay wave</span>
                </button>
              )}
              <button
                type="button"
                className={reportCopied ? 'arch-btn is-copied' : 'arch-btn'}
                title="Copy sanitized Markdown diagnostic report (zero PII or prompt text)"
                onClick={handleCopyDiagnosticReport}
              >
                {reportCopied ? (
                  <Check size={12} aria-hidden="true" />
                ) : (
                  <FileText size={12} aria-hidden="true" />
                )}
                <span>
                  {reportCopied ? 'Copied' : 'Copy diagnostic report'}
                </span>
              </button>
              {safeObsUrl && (
                <a
                  className="arch-btn arch-btn-obs"
                  href={safeObsUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  <span>Open Observatory</span>
                  <ExternalLink size={12} aria-hidden="true" />
                </a>
              )}
              <span className="arch-sr-only" aria-live="polite">
                {reportCopied ? 'Diagnostic report copied to clipboard.' : ''}
              </span>
            </div>
          </>
        ) : (
          <>
            <div className="arch-brand">
              <div className="arch-brand-mark">
                <img
                  src={AZURE_ICONS['virtual-network']}
                  alt=""
                  aria-hidden="true"
                />
              </div>
              <div className="arch-brand-copy">
                <div className="arch-brand-title-row">
                  <h1 className="arch-brand-title">
                    Azure Infrastructure &amp; Traffic Flow
                  </h1>
                </div>
                <div className="arch-brand-sub">
                  <span className="arch-posture-dot" aria-hidden="true" />
                  <span>
                    Public PaaS: <strong>Disabled</strong>
                  </span>
                  <span aria-hidden="true">·</span>
                  <span>Keyless Entra RBAC</span>
                  <span aria-hidden="true">·</span>
                  <span>12 Private DNS Zones</span>
                </div>
              </div>
            </div>

            <div
              className="arch-controls"
              role="toolbar"
              aria-label="Flow controls"
            >
              <button
                type="button"
                className={playing ? 'arch-btn is-active' : 'arch-btn'}
                aria-pressed={playing}
                title={
                  playing ? 'Pause animation (Space)' : 'Play animation (Space)'
                }
                onClick={() => setPlaying((prev) => !prev)}
              >
                {playing ? (
                  <Pause size={13} aria-hidden="true" />
                ) : (
                  <Play size={13} aria-hidden="true" />
                )}
                <span>{playing ? 'Pause' : 'Play'}</span>
              </button>

              <button
                type="button"
                className="arch-btn"
                title="Advance to next hop (Right Arrow)"
                onClick={handleStep}
              >
                <SkipForward size={13} aria-hidden="true" />
                <span>Step</span>
              </button>

              <button
                type="button"
                className="arch-btn"
                aria-label={`Animation speed ${speed.toFixed(1)}x. Click to cycle.`}
                title="Cycle animation speed"
                onClick={() => setSpeed((prev) => getNextSpeed(prev))}
              >
                {speed.toFixed(1)}×
              </button>

              <button
                type="button"
                className="arch-btn arch-btn-burst"
                title="Fire a live packet wave across all active conduits"
                onClick={handleBurst}
              >
                <Zap size={13} aria-hidden="true" />
                <span>Burst</span>
              </button>

              {onToggleTheme && (
                <button
                  type="button"
                  className="arch-btn"
                  aria-label={`Switch to ${theme === 'dark' ? 'light' : 'dark'} theme`}
                  title="Toggle Dark / Light Blueprint"
                  onClick={onToggleTheme}
                >
                  {theme === 'dark' ? (
                    <Sun size={13} aria-hidden="true" />
                  ) : (
                    <Moon size={13} aria-hidden="true" />
                  )}
                  <span>{theme === 'dark' ? 'Light' : 'Dark'}</span>
                </button>
              )}

              <a
                className="arch-btn arch-btn-repo"
                href={repoUrl}
                target="_blank"
                rel="noreferrer"
              >
                <span>GitHub Repo</span>
                <ExternalLink size={12} aria-hidden="true" />
              </a>
            </div>
          </>
        )}
      </header>

      {isLab && liveOverview && (
        <section
          className="arch-live-bar"
          aria-label="Live service health"
          data-health={liveOverview.status}
        >
          <div className="arch-live-summary">
            <span className="arch-live-pill" data-health={liveOverview.status}>
              {liveOverview.status === 'error' ||
              liveOverview.status === 'warning' ? (
                <TriangleAlert size={13} aria-hidden="true" />
              ) : (
                <CheckCircle2 size={13} aria-hidden="true" />
              )}
              <span>{liveOverview.label}</span>
            </span>
            <div
              className="arch-live-services"
              role="group"
              aria-label="Live service probes"
            >
              {liveOverview.services.map((service) => (
                <button
                  key={service.id}
                  type="button"
                  className={
                    selectedNode === service.nodeId
                      ? 'arch-service-chip is-selected'
                      : 'arch-service-chip'
                  }
                  data-health={service.status}
                  onClick={() =>
                    setSelectedNode(
                      isLab
                        ? resolveLabSelectedNode(service.nodeId)
                        : resolveSelectedNode(effectiveMode, service.nodeId),
                    )
                  }
                  title={`Inspect ${service.name} (${service.statusLabel})`}
                >
                  <span
                    className="arch-service-dot"
                    data-health={service.status}
                    aria-hidden="true"
                  />
                  <span>{service.name}</span>
                  <small>{service.statusLabel}</small>
                </button>
              ))}
            </div>
          </div>
        </section>
      )}

      {isLab && (
        <section
          className={
            isSimulatedTrace
              ? 'arch-walkthrough-bar is-simulating'
              : 'arch-walkthrough-bar'
          }
          aria-label="Guided fault and flow walkthroughs"
        >
          <span className="arch-walkthrough-label">Walkthroughs</span>
          <div
            className="arch-walkthrough-list"
            role="group"
            aria-label="Interactive fault and flow walkthroughs"
          >
            {GUIDED_WALKTHROUGHS.map((wt) => {
              const isPicked =
                isSimulatedTrace && activeWalkthrough?.id === wt.id
              return (
                <button
                  key={wt.id}
                  type="button"
                  className={
                    isPicked
                      ? 'arch-walkthrough-btn is-selected'
                      : 'arch-walkthrough-btn'
                  }
                  data-health={wt.tone}
                  aria-pressed={isPicked}
                  title={wt.shortSummary}
                  onClick={() => handleSelectWalkthrough(wt)}
                >
                  <span
                    className="arch-service-dot"
                    data-health={wt.tone}
                    aria-hidden="true"
                  />
                  <span>{wt.label}</span>
                </button>
              )
            })}
          </div>
          {isSimulatedTrace && (
            <div className="arch-sim-controls">
              <span className="arch-sim-badge">Simulated walkthrough</span>
              <button
                type="button"
                className="arch-btn arch-btn-ghost"
                onClick={handleExitLiveTrace}
              >
                <X size={12} aria-hidden="true" />
                <span>Return to live</span>
              </button>
            </div>
          )}
        </section>
      )}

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
                  Simulated walkthrough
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
                    onCopy(activeDiagnosis.reference!, 'Reference ID copied.')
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
        <section
          className="arch-stage-card"
          aria-label="Network topology diagram"
        >
          <div className="arch-stage-header">
            <div className="arch-legend">
              <span className="arch-legend-item">
                <span
                  className="arch-legend-line"
                  data-tone="edge"
                  aria-hidden="true"
                />
                <span>Ingress / Private Link</span>
              </span>
              <span className="arch-legend-item">
                <span
                  className="arch-legend-line"
                  data-tone="ai"
                  aria-hidden="true"
                />
                <span>Responses API &amp; Models</span>
              </span>
              <span className="arch-legend-item">
                <span
                  className="arch-legend-line"
                  data-tone="comms"
                  aria-hidden="true"
                />
                <span>{cfg.legendComms}</span>
              </span>
              <span className="arch-legend-item">
                <span
                  className="arch-legend-line"
                  data-tone="data"
                  aria-hidden="true"
                />
                <span>Private Data Plane</span>
              </span>
              {!isLab && (
                <span className="arch-legend-item">
                  <span
                    className="arch-legend-line"
                    data-tone="ops"
                    aria-hidden="true"
                  />
                  <span>ACR / KV / AMPLS</span>
                </span>
              )}
            </div>
            <span className="arch-orient-tag">
              {isLab ? 'Click node to inspect' : orient.toUpperCase()}
            </span>
          </div>

          <div className="arch-stage-wrap" ref={stageWrapRef}>
            <svg
              className="arch-flow-svg"
              viewBox={layout.viewBox}
              role="img"
              aria-label={
                isLab
                  ? 'Live runtime request path and troubleshooting diagram for the Lab'
                  : `Interactive Azure private infrastructure and live traffic flow diagram in ${effectiveMode === 'streamlined' ? 'Streamlined App Router' : 'Coordinator'} mode`
              }
            >
              <defs>
                <filter
                  id="arch-pkt-glow"
                  x="-80%"
                  y="-80%"
                  width="260%"
                  height="260%"
                >
                  <feGaussianBlur stdDeviation="2.8" result="coloredBlur" />
                  <feMerge>
                    <feMergeNode in="coloredBlur" />
                    <feMergeNode in="SourceGraphic" />
                  </feMerge>
                </filter>
                <marker
                  id="arch-arrow-idle"
                  viewBox="0 0 8 7"
                  markerUnits="userSpaceOnUse"
                  markerWidth="8"
                  markerHeight="7"
                  refX="7.6"
                  refY="3.5"
                  orient="auto"
                >
                  <path
                    className="arch-arrow-shape is-idle"
                    d="M 0 0.7 L 6.8 3.5 L 0 6.3 L 1.6 3.5 Z"
                  />
                </marker>
                {FLOW_TONES.map((tone) => (
                  <marker
                    key={tone}
                    id={`arch-arrow-${tone}`}
                    data-tone={tone}
                    viewBox="0 0 8 7"
                    markerUnits="userSpaceOnUse"
                    markerWidth="8"
                    markerHeight="7"
                    refX="7.6"
                    refY="3.5"
                    orient="auto"
                  >
                    <path
                      className="arch-arrow-shape"
                      data-tone={tone}
                      d="M 0 0.7 L 6.8 3.5 L 0 6.3 L 1.6 3.5 Z"
                    />
                  </marker>
                ))}
              </defs>

              {/* 1. Architecture Zones */}
              <g id="arch-layer-zones">
                {layout.zones.map((z) => (
                  <g key={z.id}>
                    <rect
                      className={
                        z.dashed ? 'arch-zone-rect is-dashed' : 'arch-zone-rect'
                      }
                      data-zone-tone={z.zoneTone}
                      x={z.x}
                      y={z.y}
                      width={z.w}
                      height={z.h}
                      rx={12}
                    />
                    <text className="arch-zone-title" x={z.x + 12} y={z.y + 19}>
                      {z.title}
                    </text>
                    <text
                      className="arch-zone-cidr"
                      x={z.x + z.w - 12}
                      y={z.y + 19}
                      textAnchor="end"
                    >
                      {z.id === 'z-foundry' ? cfg.foundryCidr : z.cidr}
                    </text>
                  </g>
                ))}
              </g>

              {/* 2. Traffic Conduits & Callouts */}
              <g id="arch-layer-conduits">
                {visibleEdges.map((edge) => {
                  const d = routes[edge.id]
                  const isHit = activeEdgeSet.has(edge.id)
                  const touchesSelected =
                    edge.from === selectedNode || edge.to === selectedNode
                  const activeOpacity = isHit
                    ? '0.95'
                    : touchesSelected
                      ? '0.45'
                      : '0'
                  const baseOpacity = isLab
                    ? activeDiagnosis
                      ? isHit || touchesSelected
                        ? '0.85'
                        : '0.24'
                      : touchesSelected
                        ? '0.88'
                        : '0.68'
                    : isHit || touchesSelected || scenario.ambient
                      ? '0.85'
                      : '0.28'
                  const baseClasses = [
                    'arch-conduit-base',
                    edge.dashed ? 'is-dashed' : '',
                  ]
                    .filter(Boolean)
                    .join(' ')
                  return (
                    <g key={edge.id}>
                      <path
                        d={d}
                        className={baseClasses}
                        opacity={baseOpacity}
                        markerEnd={
                          activeOpacity !== '0'
                            ? undefined
                            : 'url(#arch-arrow-idle)'
                        }
                        data-edge={edge.id}
                      />
                      <path
                        ref={(el) => {
                          if (el) {
                            activePathRefs.current.set(edge.id, el)
                          } else {
                            activePathRefs.current.delete(edge.id)
                          }
                        }}
                        d={d}
                        className="arch-conduit-active"
                        data-tone={edge.tone}
                        opacity={activeOpacity}
                        markerEnd={
                          activeOpacity !== '0'
                            ? `url(#arch-arrow-${edge.tone})`
                            : undefined
                        }
                        data-edge-active={edge.id}
                      />
                    </g>
                  )
                })}
                {callouts.map((c) => (
                  <text
                    key={`${c.x}-${c.y}-${c.text}`}
                    className="arch-callout"
                    data-tone={c.tone}
                    x={c.x}
                    y={c.y}
                    textAnchor="middle"
                  >
                    {c.text}
                  </text>
                ))}
              </g>

              {/* 3. Interactive Component Nodes */}
              <g id="arch-layer-nodes">
                {Object.values(nodes).map((node) => {
                  const box = layout.nodes[node.id]
                  if (!box) return null
                  const isActive = activeNodeSet.has(node.id)
                  const isSelected = selectedNode === node.id
                  const liveStatus = isLab
                    ? activeDiagnosis?.faultNodeId === node.id
                      ? activeDiagnosis.status
                      : liveOverview?.nodeStatus[node.id]
                    : undefined
                  const isFaultNode =
                    isLab && activeDiagnosis?.faultNodeId === node.id
                  const nodeLatencyMs = isLab
                    ? getNodeProbeLatencyMs(health, node.id)
                    : null
                  const latencyLabel =
                    nodeLatencyMs !== null ? `${nodeLatencyMs}ms` : null
                  const latencyPillW = latencyLabel
                    ? Math.max(42, latencyLabel.length * 6.2 + 12)
                    : 0
                  const latencyPillPos =
                    latencyLabel !== null
                      ? box.h <= 58
                        ? {
                            x: box.w - latencyPillW - 10,
                            y: 29,
                          }
                        : node.id === 'workers'
                          ? {
                              x: box.w - latencyPillW - 18,
                              y: 8,
                            }
                          : {
                              x: box.w - latencyPillW - 8,
                              y: box.h - 21,
                            }
                      : null
                  const isDim =
                    !isLab &&
                    !activeDiagnosis &&
                    !scenario.ambient &&
                    !isActive &&
                    !isSelected &&
                    liveStatus !== 'error'
                  const isTraceDim =
                    Boolean(activeDiagnosis) &&
                    !isActive &&
                    !isSelected &&
                    liveStatus !== 'error'
                  const narrowCard = box.w < 170
                  const tallBus = node.id === 'pebus' && orient === 'landscape'
                  const compactBus = node.id === 'pebus' && isCompact
                  const classes = [
                    'arch-node-g',
                    isActive ? 'is-active' : '',
                    isSelected ? 'is-selected' : '',
                    isFaultNode ? 'is-fault' : '',
                    isDim || isTraceDim ? 'is-dim' : '',
                  ]
                    .filter(Boolean)
                    .join(' ')

                  return (
                    <g
                      key={node.id}
                      className={classes}
                      data-node={node.id}
                      data-tone={node.tone}
                      data-health={liveStatus}
                      transform={`translate(${box.x}, ${box.y})`}
                      role="button"
                      tabIndex={0}
                      aria-label={`${node.name} — ${node.sub}. Inspect component details.`}
                      aria-pressed={isSelected}
                      onClick={() => setSelectedNode(node.id)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' || e.key === ' ') {
                          e.preventDefault()
                          setSelectedNode(node.id)
                        }
                      }}
                    >
                      <rect
                        className="arch-node-box"
                        x={0}
                        y={0}
                        width={box.w}
                        height={box.h}
                        rx={10}
                      />
                      <rect
                        className="arch-node-accent"
                        x={0}
                        y={0}
                        width={box.w}
                        height={3}
                        rx={1.5}
                        opacity="0.78"
                      />

                      {tallBus ? (
                        <>
                          <image
                            href={AZURE_ICONS[node.icon]}
                            x={10}
                            y={8}
                            width={20}
                            height={20}
                          />
                          <text
                            className="arch-node-title is-bus"
                            x={36}
                            y={18}
                          >
                            Private Endpoints
                          </text>
                          <text className="arch-node-cidr" x={36} y={30}>
                            Private Subnet
                          </text>
                          {tallBusEndpoints.map((ep) => {
                            const localY = ep.y - box.y
                            const isEpActive = ep.edges.some((eid) =>
                              activeEdgeSet.has(eid),
                            )
                            return (
                              <g
                                key={ep.label}
                                className={
                                  isEpActive
                                    ? 'arch-bus-ep is-active'
                                    : 'arch-bus-ep'
                                }
                                data-tone={ep.tone}
                                data-bus-ep={ep.label}
                              >
                                <rect
                                  className={
                                    isEpActive
                                      ? 'arch-bus-row is-active'
                                      : 'arch-bus-row'
                                  }
                                  x={10}
                                  y={localY - 11}
                                  width={box.w - 20}
                                  height={22}
                                  rx={6}
                                />
                                <circle
                                  className="arch-bus-dot"
                                  cx={21}
                                  cy={localY}
                                  r={3.5}
                                />
                                <text
                                  className="arch-node-sub is-bus"
                                  x={31}
                                  y={localY + 3.5}
                                >
                                  {ep.label}
                                </text>
                              </g>
                            )
                          })}
                        </>
                      ) : compactBus ? (
                        <>
                          <image
                            href={AZURE_ICONS[node.icon]}
                            x={10}
                            y={12}
                            width={26}
                            height={26}
                          />
                          <text className="arch-node-title" x={42} y={24}>
                            Private Endpoints Subnet
                          </text>
                          <text
                            className="arch-node-cidr"
                            x={box.w - 10}
                            y={24}
                            textAnchor="end"
                          >
                            Private Subnet
                          </text>
                          {compactChips.map((chip) => {
                            const isChipActive = chip.edges.some((eid) =>
                              activeEdgeSet.has(eid),
                            )
                            return (
                              <g
                                key={chip.label}
                                className={
                                  isChipActive
                                    ? 'arch-bus-ep is-active'
                                    : 'arch-bus-ep'
                                }
                                data-tone={chip.tone}
                                data-bus-ep={chip.label}
                              >
                                <rect
                                  className={
                                    isChipActive
                                      ? 'arch-pe-chip is-active'
                                      : 'arch-pe-chip'
                                  }
                                  x={chip.x}
                                  y={44}
                                  width={chip.width}
                                  height={21}
                                  rx={5}
                                />
                                <text
                                  className="arch-pe-chip-text"
                                  x={chip.x + chip.width / 2}
                                  y={58}
                                  textAnchor="middle"
                                >
                                  {chip.label}
                                </text>
                              </g>
                            )
                          })}
                        </>
                      ) : narrowCard ? (
                        <>
                          <image
                            href={AZURE_ICONS[node.icon]}
                            x={(box.w - 26) / 2}
                            y={box.h >= 110 ? 18 : 10}
                            width={26}
                            height={26}
                          />
                          <text
                            className="arch-node-title is-narrow"
                            x={box.w / 2}
                            y={box.h >= 110 ? 60 : 50}
                            textAnchor="middle"
                          >
                            {node.shortName ?? node.name.replace('Azure ', '')}
                          </text>
                          <text
                            className="arch-node-sub is-narrow"
                            x={box.w / 2}
                            y={box.h >= 110 ? 76 : 64}
                            textAnchor="middle"
                          >
                            {box.w < 140 && node.sub.length > 18
                              ? `${node.sub.slice(0, 17)}…`
                              : node.sub}
                          </text>
                          {box.h >= 84 && (
                            <text
                              className="arch-node-cidr is-narrow"
                              x={box.w / 2}
                              y={box.h - (box.h >= 110 ? 16 : 10)}
                              textAnchor="middle"
                            >
                              {node.cidr}
                            </text>
                          )}
                        </>
                      ) : box.h <= 58 ? (
                        <>
                          <image
                            href={AZURE_ICONS[node.icon]}
                            x={10}
                            y={(box.h - 26) / 2}
                            width={26}
                            height={26}
                          />
                          <text className="arch-node-title" x={44} y={24}>
                            {node.name}
                          </text>
                          <text className="arch-node-sub" x={44} y={40}>
                            {node.sub}
                          </text>
                          <text
                            className="arch-node-cidr"
                            x={latencyPillPos ? box.w - 20 : box.w - 12}
                            y={latencyPillPos ? 20 : 31}
                            textAnchor="end"
                          >
                            {node.cidr}
                          </text>
                        </>
                      ) : (
                        <>
                          <image
                            href={AZURE_ICONS[node.icon]}
                            x={10}
                            y={Math.min(18, (box.h - 28) / 2)}
                            width={28}
                            height={28}
                          />
                          <text
                            className="arch-node-title"
                            x={44}
                            y={box.h <= 70 ? 24 : 26}
                          >
                            {node.name}
                          </text>
                          <text
                            className="arch-node-sub"
                            x={44}
                            y={box.h <= 70 ? 41 : 44}
                          >
                            {node.sub}
                          </text>
                          <text
                            className="arch-node-cidr"
                            x={44}
                            y={box.h <= 70 ? 57 : 62}
                          >
                            {node.cidr}
                          </text>
                        </>
                      )}

                      {latencyLabel && latencyPillPos && (
                        <g
                          className="arch-latency-pill"
                          data-latency-node={node.id}
                          data-health={liveStatus}
                        >
                          <rect
                            className="arch-latency-pill-bg"
                            x={latencyPillPos.x}
                            y={latencyPillPos.y}
                            width={latencyPillW}
                            height={16}
                            rx={4}
                          />
                          <text
                            className="arch-latency-pill-text"
                            x={latencyPillPos.x + latencyPillW / 2}
                            y={latencyPillPos.y + 11.2}
                            textAnchor="middle"
                          >
                            {latencyLabel}
                          </text>
                        </g>
                      )}

                      {liveStatus && (
                        <circle
                          className="arch-health-dot"
                          data-health={liveStatus}
                          cx={box.w - 10}
                          cy={12}
                          r={4}
                          aria-hidden="true"
                        />
                      )}
                    </g>
                  )
                })}
              </g>

              {/* 4. Dynamic Packet & Arrival Pulse Layers */}
              <g ref={pulseLayerRef} id="arch-layer-pulses" />
              <g ref={packetLayerRef} id="arch-layer-packets" />
            </svg>
          </div>
        </section>

        <aside className="arch-side-col" aria-label="Telemetry and inspector">
          {isLab ? (
            <section className="arch-panel" aria-label="Live request traces">
              <div className="arch-panel-head">
                <h2 className="arch-panel-title">Recent Requests (This Tab)</h2>
                <span className="arch-orient-tag">
                  {measurements.length}{' '}
                  {measurements.length === 1 ? 'request' : 'requests'}
                </span>
              </div>
              <div className="arch-stat-strip">
                <div className="arch-stat-box">
                  <div className="arch-stat-num">{measurements.length}</div>
                  <div className="arch-stat-lbl">Requests</div>
                </div>
                <div className="arch-stat-box">
                  <div
                    className="arch-stat-num"
                    data-health={
                      issueCountThisTab > 0
                        ? measurements.some(
                            (m) =>
                              m.outcome === 'failed' ||
                              m.outcome === 'timed-out',
                          )
                          ? 'error'
                          : 'warning'
                        : 'healthy'
                    }
                  >
                    {issueCountThisTab}
                  </div>
                  <div className="arch-stat-lbl">Issues</div>
                </div>
                <div className="arch-stat-box">
                  <div className="arch-stat-num">
                    {avgLatencyMs === null
                      ? '—'
                      : `${(avgLatencyMs / 1000).toFixed(1)}s`}
                  </div>
                  <div className="arch-stat-lbl">Avg time</div>
                </div>
              </div>
              {recentRequests.length === 0 ? (
                <div className="arch-trace-empty">
                  <p>
                    Send a message in Try an agent to trace live hops and
                    timings here.
                  </p>
                  {onTryAgent && (
                    <button
                      type="button"
                      className="arch-btn arch-btn-primary arch-try-cta"
                      onClick={onTryAgent}
                    >
                      <MessageSquare size={12} aria-hidden="true" />
                      <span>Try an agent to capture a real trace</span>
                    </button>
                  )}
                </div>
              ) : (
                <ul className="arch-trace-list" aria-label="Traceable requests">
                  {recentRequests.map((item) => {
                    const diag = diagnoseMeasurement(item, effectiveMode)
                    const isPicked = selectedMeasurementId === item.id
                    const stageTiming = formatTurnTimings(item.timings)
                    return (
                      <li key={item.id}>
                        <button
                          type="button"
                          className={
                            isPicked
                              ? 'arch-trace-item is-selected'
                              : 'arch-trace-item'
                          }
                          data-health={diag.status}
                          aria-pressed={isPicked}
                          aria-label={`Trace ${item.agent} (${diag.badge}, ${(item.duration / 1000).toFixed(1)}s)`}
                          onClick={() => handleInspectRequest(item)}
                        >
                          <span
                            className="arch-service-dot"
                            data-health={diag.status}
                            aria-hidden="true"
                          />
                          <span className="arch-trace-copy">
                            <span className="arch-trace-title">
                              {item.agent}
                              <small>
                                {(item.duration / 1000).toFixed(1)}s
                              </small>
                            </span>
                            <span className="arch-trace-sub">{diag.badge}</span>
                            {stageTiming && (
                              <span className="arch-trace-timings">
                                {stageTiming}
                              </span>
                            )}
                          </span>
                        </button>
                      </li>
                    )
                  })}
                </ul>
              )}
            </section>
          ) : (
            <section className="arch-panel" aria-label="Backbone telemetry">
              <div className="arch-panel-head">
                <h2 className="arch-panel-title">Backbone Telemetry</h2>
                <span className="arch-orient-tag">{pktRate} pkt/s</span>
              </div>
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

          <section
            className="arch-panel"
            aria-label="Component inspector"
            aria-live="polite"
          >
            <div className="arch-panel-head">
              <h2 className="arch-panel-title">Component Inspector</h2>
              <span className="arch-orient-tag">Click or Enter node</span>
            </div>
            <div className="arch-inspector-head">
              <div className="arch-inspector-icon">
                <img
                  src={AZURE_ICONS[inspectedNode.icon]}
                  alt={inspectedNode.name}
                />
              </div>
              <div>
                <h3 className="arch-inspector-name">{inspectedNode.name}</h3>
                <div className="arch-inspector-role">
                  {inspectedNode.sub} · {inspectedNode.cidr}
                </div>
              </div>
            </div>
            {inspectedDiagnostic && (
              <div
                className="arch-diag-box"
                data-health={inspectedDiagnostic.status}
              >
                <div className="arch-diag-head">
                  <span
                    className="arch-service-dot"
                    data-health={inspectedDiagnostic.status}
                    aria-hidden="true"
                  />
                  <strong>{inspectedDiagnostic.statusLabel}</strong>
                  <span
                    className="arch-diag-probe-tag"
                    data-probe-kind={inspectedDiagnostic.probeKind}
                  >
                    {inspectedDiagnostic.probeLabel}
                  </span>
                </div>
                {inspectedDiagnostic.probeMeta && (
                  <div className="arch-diag-meta">
                    {inspectedDiagnostic.probeMeta}
                  </div>
                )}
                <p className="arch-diag-summary">
                  {inspectedDiagnostic.summary}
                </p>
                {activeMeasurement?.timings && (
                  <div
                    className="arch-timing-breakdown"
                    aria-label="Turn stage timings"
                  >
                    <div className="arch-timing-head">
                      <span>
                        {isSimulatedTrace
                          ? 'Simulated turn timings'
                          : 'Turn timings'}
                      </span>
                      <span>
                        {(activeMeasurement.timings.totalMs / 1000).toFixed(1)}s
                        total
                      </span>
                    </div>
                    <ul className="arch-probe-list arch-timing-list">
                      {activeMeasurement.timings.triageMs !== undefined && (
                        <li
                          className="arch-probe-row"
                          data-health={
                            activeMeasurement.timings.triageMs >=
                              SLOW_TRIAGE_MS &&
                            activeMeasurement.timings.triageMs >=
                              activeMeasurement.timings.totalMs / 2
                              ? 'warning'
                              : 'healthy'
                          }
                        >
                          <span
                            className="arch-service-dot"
                            data-health={
                              activeMeasurement.timings.triageMs >=
                                SLOW_TRIAGE_MS &&
                              activeMeasurement.timings.triageMs >=
                                activeMeasurement.timings.totalMs / 2
                                ? 'warning'
                                : 'healthy'
                            }
                            aria-hidden="true"
                          />
                          <span className="arch-probe-name">Triage</span>
                          <span className="arch-probe-detail">
                            {(
                              activeMeasurement.timings.triageMs / 1000
                            ).toFixed(1)}
                            s · {Math.round(activeMeasurement.timings.triageMs)}
                            ms
                          </span>
                        </li>
                      )}
                      {activeMeasurement.timings.specialistMs !== undefined && (
                        <li
                          className="arch-probe-row"
                          data-health={
                            activeDiagnosis?.badge === 'SLOW' &&
                            activeDiagnosis.faultNodeId !== 'triage'
                              ? 'warning'
                              : 'healthy'
                          }
                        >
                          <span
                            className="arch-service-dot"
                            data-health={
                              activeDiagnosis?.badge === 'SLOW' &&
                              activeDiagnosis.faultNodeId !== 'triage'
                                ? 'warning'
                                : 'healthy'
                            }
                            aria-hidden="true"
                          />
                          <span className="arch-probe-name">
                            {(activeMeasurement.timings.specialists?.length ??
                              0) > 1
                              ? 'Specialists'
                              : 'Specialist'}
                          </span>
                          <span className="arch-probe-detail">
                            {(
                              activeMeasurement.timings.specialistMs / 1000
                            ).toFixed(1)}
                            s ·{' '}
                            {Math.round(activeMeasurement.timings.specialistMs)}
                            ms
                          </span>
                        </li>
                      )}
                      {isSimulatedTrace &&
                        activeWalkthrough?.toolMs !== undefined && (
                          <li className="arch-probe-row" data-health="healthy">
                            <span
                              className="arch-service-dot"
                              data-health="healthy"
                              aria-hidden="true"
                            />
                            <span className="arch-probe-name">MCP tools</span>
                            <span className="arch-probe-detail">
                              {Math.round(activeWalkthrough.toolMs)}ms
                              {activeWalkthrough.toolNames?.length
                                ? ` · ${activeWalkthrough.toolNames.length} checks`
                                : ''}
                            </span>
                          </li>
                        )}
                      {activeMeasurement.timings.specialists?.map((branch) => {
                        const slowest = slowestSpecialist(
                          activeMeasurement.timings,
                        )
                        const isSlowest =
                          (activeMeasurement.timings?.specialists?.length ??
                            0) > 1 && slowest?.id === branch.id
                        const branchHealth =
                          branch.status === 'failed'
                            ? 'error'
                            : branch.status === 'incomplete' ||
                                (isSlowest && activeDiagnosis?.badge === 'SLOW')
                              ? 'warning'
                              : 'healthy'
                        return (
                          <li
                            key={branch.id}
                            className="arch-probe-row arch-timing-branch"
                            data-health={branchHealth}
                          >
                            <span
                              className="arch-service-dot"
                              data-health={branchHealth}
                              aria-hidden="true"
                            />
                            <span className="arch-probe-name">
                              {branch.label}
                            </span>
                            <span className="arch-probe-detail">
                              {branch.status !== 'completed'
                                ? `${branch.status} · `
                                : isSlowest
                                  ? 'slowest · '
                                  : ''}
                              {Math.round(branch.elapsedMs)}ms
                            </span>
                          </li>
                        )
                      })}
                    </ul>
                  </div>
                )}
                {inspectedDiagnostic.agentProbes &&
                  inspectedDiagnostic.agentProbes.length > 0 && (
                    <ul
                      className="arch-probe-list"
                      aria-label="Per-agent Foundry probes"
                    >
                      {inspectedDiagnostic.agentProbes.map((probe) => {
                        const isSlow = isFoundryAgentSlow(probe)
                        const probeHealth =
                          probe.status !== 'ready'
                            ? 'error'
                            : isSlow
                              ? 'warning'
                              : 'healthy'
                        return (
                          <li
                            key={probe.id}
                            className="arch-probe-row"
                            data-health={probeHealth}
                          >
                            <span
                              className="arch-service-dot"
                              data-health={probeHealth}
                              aria-hidden="true"
                            />
                            <span className="arch-probe-name">
                              {probe.agent}
                            </span>
                            <span className="arch-probe-detail">
                              {probe.status !== 'ready'
                                ? `${probe.errorType ?? 'Unavailable'}${
                                    probe.elapsedMs !== undefined
                                      ? ` · ${Math.round(probe.elapsedMs)}ms`
                                      : ''
                                  }`
                                : isSlow
                                  ? `Slow · ${Math.round(probe.elapsedMs!)}ms`
                                  : `Ready${
                                      probe.elapsedMs !== undefined
                                        ? ` · ${Math.round(probe.elapsedMs)}ms`
                                        : ''
                                    }`}
                            </span>
                          </li>
                        )
                      })}
                    </ul>
                  )}
                {inspectedDiagnostic.checks.length > 0 && (
                  <ul className="arch-diag-checks">
                    {inspectedDiagnostic.checks.map((check) => (
                      <li key={check}>{check}</li>
                    ))}
                  </ul>
                )}
              </div>
            )}
            {isLab && requestsForInspectedNode.length > 0 && (
              <div
                className="arch-node-requests"
                aria-label="Recent tab requests touching this hop"
              >
                <div className="arch-timing-head">
                  <span>Recent tab requests on this hop</span>
                  <span>{requestsForInspectedNode.length}</span>
                </div>
                <ul className="arch-node-request-list">
                  {requestsForInspectedNode.map(
                    ({ measurement, diagnosis, isFaultHop }) => {
                      const isPicked = selectedMeasurementId === measurement.id
                      return (
                        <li key={measurement.id}>
                          <button
                            type="button"
                            className={
                              isPicked
                                ? 'arch-node-request-btn is-selected'
                                : 'arch-node-request-btn'
                            }
                            data-health={diagnosis.status}
                            onClick={() => handleInspectRequest(measurement)}
                          >
                            <span
                              className="arch-service-dot"
                              data-health={diagnosis.status}
                              aria-hidden="true"
                            />
                            <span className="arch-node-request-name">
                              {measurement.agent}
                            </span>
                            <span className="arch-node-request-meta">
                              {isFaultHop ? 'Fault hop · ' : ''}
                              {diagnosis.badge} ·{' '}
                              {(measurement.duration / 1000).toFixed(1)}s
                            </span>
                          </button>
                        </li>
                      )
                    },
                  )}
                </ul>
              </div>
            )}
            {isLab ? (
              <details className="arch-specs-disclosure" open={specsOpen}>
                <summary
                  className="arch-specs-summary"
                  onClick={(event) => {
                    event.preventDefault()
                    setSpecsOverride({
                      key: specsContextKey,
                      open: !specsOpen,
                    })
                  }}
                >
                  <span>Infrastructure specs</span>
                  <ChevronDown size={14} aria-hidden="true" />
                </summary>
                <dl className="arch-spec-grid">
                  {Object.entries(inspectedNode.specs).map(([key, value]) => (
                    <div key={key} className="arch-spec-row">
                      <dt className="arch-spec-k">{key}</dt>
                      <dd className="arch-spec-v">{value}</dd>
                    </div>
                  ))}
                </dl>
              </details>
            ) : (
              <dl className="arch-spec-grid">
                {Object.entries(inspectedNode.specs).map(([key, value]) => (
                  <div key={key} className="arch-spec-row">
                    <dt className="arch-spec-k">{key}</dt>
                    <dd className="arch-spec-v">{value}</dd>
                  </div>
                ))}
              </dl>
            )}
          </section>

          {(!isLab || activeDiagnosis) && (
            <section
              className="arch-panel"
              aria-label={
                activeDiagnosis ? 'Traced request hops' : 'Simulated flow steps'
              }
            >
              <div className="arch-panel-head">
                <h2 className="arch-panel-title">
                  {activeDiagnosis
                    ? 'Traced Request Hops'
                    : 'Simulated Flow Steps'}
                </h2>
                <span className="arch-orient-tag">
                  {isSimulatedTrace
                    ? 'Simulated walkthrough'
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
