import {
  ExternalLink,
  Moon,
  Pause,
  Play,
  Shield,
  SkipForward,
  Sun,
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
import './architecture.css'
import { AZURE_ICONS } from './icons'
import {
  DEFAULT_ARCH_MODE,
  DEFAULT_SCENARIO_INDEX,
  LAYOUTS,
  PE_COMPACT_CHIPS,
  getActiveEdgesForMode,
  getActiveStep,
  getArchConfig,
  getNextSpeed,
  getNextStepIndex,
  getNodesForMode,
  getOrientationForWidth,
  getScenario,
  resolveSelectedNode,
  type ArchMode,
  type EdgeDef,
  type FlowTone,
  type Orientation,
  type PlaybackSpeed,
} from './topology'

const SVG_NS = 'http://www.w3.org/2000/svg'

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
  speed: number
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

function computePeChipPositions() {
  const boxW = LAYOUTS.portrait.nodes.pebus.w
  const totalW =
    PE_COMPACT_CHIPS.reduce((sum, chip) => sum + chip.width, 0) +
    (PE_COMPACT_CHIPS.length - 1) * 5
  const startX = (boxW - totalW) / 2
  const positions: Array<(typeof PE_COMPACT_CHIPS)[number] & { x: number }> = []
  let offset = startX
  for (const chip of PE_COMPACT_CHIPS) {
    positions.push({ ...chip, x: offset })
    offset += chip.width + 5
  }
  return positions
}

const PE_CHIP_POSITIONS = computePeChipPositions()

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
  theme?: 'light' | 'dark'
  onToggleTheme?: () => void
  repoUrl?: string
}

export function ArchitectureFlowView({
  variant = 'lab',
  autoRouteEnabled,
  theme = 'dark',
  onToggleTheme,
  repoUrl = 'https://github.com/michael-rechani/foundry-agent-accelerator',
}: ArchitectureFlowViewProps) {
  const [archMode, setArchMode] = useState<ArchMode>(DEFAULT_ARCH_MODE)
  const [orient, setOrient] = useState<Orientation>('landscape')
  const [scenarioIdx, setScenarioIdx] = useState<number>(DEFAULT_SCENARIO_INDEX)
  const [stepIdx, setStepIdx] = useState<number>(0)
  const [playing, setPlaying] = useState<boolean>(() => !prefersReducedMotion())
  const [speed, setSpeed] = useState<PlaybackSpeed>(1.0)
  const [bastionEnabled, setBastionEnabled] = useState<boolean>(false)
  const [selectedNode, setSelectedNode] = useState<string>(
    getArchConfig(DEFAULT_ARCH_MODE).defaultNode,
  )
  const [totalPackets, setTotalPackets] = useState<number>(0)
  const [pktRate, setPktRate] = useState<string>('0.0')

  const wireIdRef = useRef<number>(100)
  const [wireLog, setWireLog] = useState<WireEntry[]>(buildInitialWireEntries)

  const stageWrapRef = useRef<HTMLDivElement | null>(null)
  const packetLayerRef = useRef<SVGGElement | null>(null)
  const pulseLayerRef = useRef<SVGGElement | null>(null)
  const activePathRefs = useRef<Map<string, SVGPathElement>>(new Map())

  const packetsRef = useRef<PacketState[]>([])
  const pktWindowRef = useRef<number[]>([])
  const totalPacketsRef = useRef<number>(0)
  const stepTimerRef = useRef<number>(0)
  const spawnTimerRef = useRef<number>(0)
  const lastUiSyncRef = useRef<number>(0)
  const arrivalIdsRef = useRef<Set<number>>(new Set())

  const cfg = useMemo(() => getArchConfig(archMode), [archMode])
  const nodes = useMemo(() => getNodesForMode(archMode), [archMode])
  const activeEdges = useMemo(
    () => getActiveEdgesForMode(archMode, bastionEnabled),
    [archMode, bastionEnabled],
  )
  const edgeMap = useMemo(
    () => Object.fromEntries(cfg.edges.map((e) => [e.id, e])),
    [cfg.edges],
  )
  const layout = LAYOUTS[orient]
  const routes =
    orient === 'portrait' ? cfg.portraitRoutes : cfg.landscapeRoutes
  const callouts =
    orient === 'portrait' ? cfg.portraitCallouts : cfg.landscapeCallouts
  const scenario = getScenario(archMode, scenarioIdx)
  const step = getActiveStep(archMode, scenarioIdx, stepIdx, bastionEnabled)

  const activeEdgeSet = useMemo(() => new Set(step.edges), [step.edges])
  const activeNodeSet = useMemo(() => new Set(step.nodes), [step.nodes])

  const liveStateRef = useRef({
    archMode,
    scenarioIdx,
    stepIdx,
    playing,
    speed,
    bastionEnabled,
    cfg,
    nodes,
    activeEdges,
    edgeMap,
    scenario,
    step,
  })
  useEffect(() => {
    liveStateRef.current = {
      archMode,
      scenarioIdx,
      stepIdx,
      playing,
      speed,
      bastionEnabled,
      cfg,
      nodes,
      activeEdges,
      edgeMap,
      scenario,
      step,
    }
  })

  const pushEdgesToWire = useCallback(
    (edgeIds: string[], modeForLookup?: ArchMode) => {
      const targetMode = modeForLookup ?? liveStateRef.current.archMode
      const targetCfg = getArchConfig(targetMode)
      const targetNodes = getNodesForMode(targetMode)
      const map = Object.fromEntries(targetCfg.edges.map((e) => [e.id, e]))
      const list = edgeIds
        .map((id) => map[id])
        .filter((e): e is EdgeDef => Boolean(e))
      if (!list.length) return
      const fresh = buildWireEntries(list, targetNodes, wireIdRef)
      setWireLog((prev) => [...fresh, ...prev].slice(0, 10))
    },
    [],
  )

  const spawnPacketOnEdge = useCallback((edgeId: string, delayProgress = 0) => {
    const packetLayer = packetLayerRef.current
    const pathEl = activePathRefs.current.get(edgeId)
    const edge = liveStateRef.current.edgeMap[edgeId]
    if (!packetLayer || !pathEl || !edge) return
    if (typeof pathEl.getTotalLength !== 'function') return
    const len = pathEl.getTotalLength()
    if (!len || len < 2) return

    const group = createSvgElement('g', {
      filter: 'url(#arch-pkt-glow)',
      'data-tone': edge.tone,
      opacity: delayProgress > 0 ? '0' : '1',
    })
    const tail2 = createSvgElement('circle', {
      class: 'arch-pkt-tail',
      r: '2.3',
      opacity: '0.3',
    })
    const tail1 = createSvgElement('circle', {
      class: 'arch-pkt-tail',
      r: '3.2',
      opacity: '0.6',
    })
    const head = createSvgElement('circle', {
      class: 'arch-pkt-head',
      r: '4.4',
    })
    group.appendChild(tail2)
    group.appendChild(tail1)
    group.appendChild(head)
    packetLayer.appendChild(group)

    const jitter = 0.92 + (packetsRef.current.length % 5) * 0.04
    packetsRef.current.push({
      edgeId,
      path: pathEl,
      len,
      tone: edge.tone,
      t: -delayProgress,
      speed: (0.42 + (len < 120 ? 0.35 : 0)) * jitter,
      el: group,
      head,
      tail1,
      tail2,
    })
  }, [])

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
        const p = (now - start) / 480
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

  const spawnStepBurst = useCallback(
    (edgeIds: string[], logToWire: boolean, modeForLookup?: ArchMode) => {
      edgeIds.forEach((eid, idx) => {
        spawnPacketOnEdge(eid, idx * 0.08)
        spawnPacketOnEdge(eid, idx * 0.08 + 0.32)
      })
      if (logToWire) {
        pushEdgesToWire(edgeIds, modeForLookup)
      }
    },
    [pushEdgesToWire, spawnPacketOnEdge],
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

  // Responsive orientation switching (Landscape >= 720px, Portrait < 720px)
  useEffect(() => {
    const el = stageWrapRef.current
    if (!el) return
    const syncOrientation = (width: number) => {
      if (width <= 0) return
      const desired = getOrientationForWidth(width)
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
  }, [])

  // Reset moving packets whenever the SVG route geometry changes
  useEffect(() => {
    clearDynamicLayers()
    const currentStep = liveStateRef.current.step
    spawnStepBurst(currentStep.edges, false)
    return () => clearDynamicLayers()
  }, [archMode, orient, clearDynamicLayers, spawnStepBurst])

  // Animation loop
  useEffect(() => {
    let rafId = 0
    let lastTick = performance.now()
    const tick = (now: number) => {
      const dt = Math.min(0.05, Math.max(0, (now - lastTick) / 1000))
      lastTick = now
      const cur = liveStateRef.current

      if (cur.playing) {
        stepTimerRef.current += dt * cur.speed
        spawnTimerRef.current += dt * cur.speed

        if (spawnTimerRef.current >= 0.72) {
          spawnTimerRef.current = 0
          cur.step.edges.forEach((eid) => spawnPacketOnEdge(eid, 0))
          if (cur.scenario.ambient && cur.activeEdges.length > 0) {
            const idx = Math.floor((now / 137) % cur.activeEdges.length)
            spawnPacketOnEdge(cur.activeEdges[idx].id, 0)
          }
        }

        if (stepTimerRef.current >= 3.4) {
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
            cur.bastionEnabled,
          )
          setStepIdx(nextIdx)
          spawnStepBurst(nextStep.edges, true, cur.archMode)
        }

        const alive: PacketState[] = []
        let arrived = false
        for (const p of packetsRef.current) {
          p.t += dt * p.speed * cur.speed
          if (p.t < 0) {
            p.el.setAttribute('opacity', '0')
            alive.push(p)
            continue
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
          const pt = p.path.getPointAtLength(p.t * p.len)
          const t1 = p.path.getPointAtLength(Math.max(0, p.t - 0.055) * p.len)
          const t2 = p.path.getPointAtLength(Math.max(0, p.t - 0.11) * p.len)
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
  }, [clearDynamicLayers, spawnArrivalRing, spawnPacketOnEdge, spawnStepBurst])

  const handleSwitchMode = useCallback(
    (nextMode: ArchMode) => {
      if (nextMode === archMode) return
      setArchMode(nextMode)
      setStepIdx(0)
      stepTimerRef.current = 0
      setSelectedNode((prev) => resolveSelectedNode(nextMode, prev))
      const firstStep = getActiveStep(nextMode, scenarioIdx, 0, bastionEnabled)
      const nextCfg = getArchConfig(nextMode)
      const nextNodes = getNodesForMode(nextMode)
      const map = Object.fromEntries(nextCfg.edges.map((e) => [e.id, e]))
      const list = firstStep.edges
        .map((id) => map[id])
        .filter((e): e is EdgeDef => Boolean(e))
      setWireLog(buildWireEntries(list, nextNodes, wireIdRef).slice(0, 10))
    },
    [archMode, bastionEnabled, scenarioIdx],
  )

  const handleSelectScenario = useCallback(
    (idx: number) => {
      setScenarioIdx(idx)
      setStepIdx(0)
      stepTimerRef.current = 0
      const nextStep = getActiveStep(archMode, idx, 0, bastionEnabled)
      spawnStepBurst(nextStep.edges, true, archMode)
    },
    [archMode, bastionEnabled, spawnStepBurst],
  )

  const handleStep = useCallback(() => {
    const nextIdx = getNextStepIndex(archMode, scenarioIdx, stepIdx)
    const nextStep = getActiveStep(
      archMode,
      scenarioIdx,
      nextIdx,
      bastionEnabled,
    )
    setStepIdx(nextIdx)
    stepTimerRef.current = 0
    spawnStepBurst(nextStep.edges, true, archMode)
  }, [archMode, bastionEnabled, scenarioIdx, stepIdx, spawnStepBurst])

  const handleBurst = useCallback(() => {
    activeEdges.forEach((edge, i) => {
      spawnPacketOnEdge(edge.id, (i % 5) * 0.06)
    })
    pushEdgesToWire(step.edges, archMode)
  }, [activeEdges, archMode, pushEdgesToWire, spawnPacketOnEdge, step.edges])

  const handleToggleBastion = useCallback(() => {
    const next = !bastionEnabled
    setBastionEnabled(next)
    if (next) {
      setSelectedNode('bastion')
      spawnStepBurst(['e-bastion-jump', 'e-jump-aca'], true, archMode)
    } else {
      clearDynamicLayers()
      const refreshed = getActiveStep(archMode, scenarioIdx, stepIdx, false)
      spawnStepBurst(refreshed.edges, false, archMode)
    }
  }, [
    archMode,
    bastionEnabled,
    clearDynamicLayers,
    scenarioIdx,
    spawnStepBurst,
    stepIdx,
  ])

  // Global keyboard shortcuts (never hijack inputs or focused interactive controls)
  useEffect(() => {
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
      } else if (e.key >= '0' && e.key <= '6' && !isInteractive) {
        handleSelectScenario(Number(e.key))
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [handleSelectScenario, handleStep])

  const handleModeTabKeyDown = (e: ReactKeyboardEvent<HTMLButtonElement>) => {
    if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
      e.preventDefault()
      handleSwitchMode(archMode === 'streamlined' ? 'current' : 'streamlined')
    }
  }

  const inspectedNode = nodes[selectedNode] ?? nodes[cfg.defaultNode]
  const progressKey = `${(stepIdx % scenario.steps.length) + 1}/${scenario.steps.length}`
  const isCompact = orient === 'portrait'

  return (
    <div
      className={
        variant === 'standalone'
          ? 'arch-explorer is-standalone'
          : 'arch-explorer'
      }
      data-mode={archMode}
      data-orientation={orient}
    >
      <header className="arch-topbar">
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
              {variant === 'lab' && autoRouteEnabled !== undefined && (
                <span
                  className={
                    autoRouteEnabled
                      ? 'arch-lab-status is-auto'
                      : 'arch-lab-status'
                  }
                  title="Indicates which routing pattern is active in this Lab instance. You can freely compare both patterns below."
                >
                  {autoRouteEnabled
                    ? 'Auto-Route active in this Lab'
                    : 'Coordinator mode in this Lab'}
                </span>
              )}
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

          <button
            type="button"
            className={
              bastionEnabled
                ? 'arch-btn arch-btn-bastion is-active'
                : 'arch-btn arch-btn-bastion'
            }
            aria-pressed={bastionEnabled}
            title="Preview optional off-by-default Azure Bastion & Jumpbox VM fallback path"
            onClick={handleToggleBastion}
          >
            <Shield size={13} aria-hidden="true" />
            <span>{bastionEnabled ? 'Bastion: On' : 'Bastion: Off'}</span>
          </button>

          {variant === 'standalone' && onToggleTheme && (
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

          {variant === 'standalone' && (
            <a
              className="arch-btn arch-btn-repo"
              href={repoUrl}
              target="_blank"
              rel="noreferrer"
            >
              <span>GitHub Repo</span>
              <ExternalLink size={12} aria-hidden="true" />
            </a>
          )}
        </div>
      </header>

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
            <span>Streamlined: App Router → Direct</span>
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
            <span>Current: Coordinator → Specialists</span>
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

      <nav
        className="arch-scenario-bar"
        aria-label="Infrastructure traffic scenarios"
      >
        {cfg.scenarios.map((sc, idx) => (
          <button
            key={sc.id}
            type="button"
            data-tone={sc.tone}
            aria-pressed={idx === scenarioIdx}
            className={
              idx === scenarioIdx ? 'arch-pill is-active' : 'arch-pill'
            }
            onClick={() => handleSelectScenario(idx)}
          >
            <span className="arch-swatch" aria-hidden="true" />
            <span>{sc.label}</span>
          </button>
        ))}
      </nav>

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

      <div
        id="arch-flow-tabpanel"
        role="tabpanel"
        aria-labelledby={
          archMode === 'streamlined'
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
              <span className="arch-legend-item">
                <span
                  className="arch-legend-line"
                  data-tone="ops"
                  aria-hidden="true"
                />
                <span>CI / ACR / KV / AMPLS</span>
              </span>
            </div>
            <span className="arch-orient-tag">{orient.toUpperCase()}</span>
          </div>

          <div className="arch-stage-wrap" ref={stageWrapRef}>
            <svg
              className="arch-flow-svg"
              viewBox={layout.viewBox}
              role="img"
              aria-label={`Interactive Azure private infrastructure and live traffic flow diagram in ${archMode === 'streamlined' ? 'Streamlined App Router' : 'Coordinator'} mode`}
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
                {cfg.edges.map((edge) => {
                  const d = routes[edge.id]
                  const isOptionalOff =
                    edge.optionalGroup === 'bastion' && !bastionEnabled
                  const isHit = !isOptionalOff && activeEdgeSet.has(edge.id)
                  const touchesSelected =
                    edge.from === selectedNode || edge.to === selectedNode
                  const activeOpacity = isOptionalOff
                    ? '0'
                    : isHit
                      ? '0.95'
                      : touchesSelected
                        ? '0.45'
                        : '0'
                  const baseOpacity = isOptionalOff
                    ? touchesSelected
                      ? '0.42'
                      : '0.2'
                    : isHit || touchesSelected || scenario.ambient
                      ? '0.85'
                      : '0.28'
                  const baseClasses = [
                    'arch-conduit-base',
                    edge.dashed ? 'is-dashed' : '',
                    isOptionalOff ? 'is-optional-off' : '',
                  ]
                    .filter(Boolean)
                    .join(' ')
                  return (
                    <g key={edge.id}>
                      <path
                        d={d}
                        className={baseClasses}
                        opacity={baseOpacity}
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
                        data-edge-active={edge.id}
                      />
                    </g>
                  )
                })}
                {callouts.map((c) => {
                  const calloutText =
                    c.bastionCallout && bastionEnabled
                      ? 'OPTIONAL FALLBACK · ENABLED'
                      : c.text
                  const calloutTone =
                    c.bastionCallout && bastionEnabled ? 'comms' : c.tone
                  return (
                    <text
                      key={`${c.x}-${c.y}-${c.text}`}
                      className="arch-callout"
                      data-tone={calloutTone}
                      x={c.x}
                      y={c.y}
                      textAnchor="middle"
                    >
                      {calloutText}
                    </text>
                  )
                })}
              </g>

              {/* 3. Interactive Component Nodes */}
              <g id="arch-layer-nodes">
                {Object.values(nodes).map((node) => {
                  const box = layout.nodes[node.id]
                  if (!box) return null
                  const isOptionalNode = node.optionalGroup === 'bastion'
                  const isOptionalOff = isOptionalNode && !bastionEnabled
                  const isOptionalOn = isOptionalNode && bastionEnabled
                  const isActive = !isOptionalOff && activeNodeSet.has(node.id)
                  const isSelected = selectedNode === node.id
                  const isDim =
                    !scenario.ambient &&
                    !isActive &&
                    !isSelected &&
                    !isOptionalOff
                  const narrowCard = box.w < 145
                  const tallBus = node.id === 'pebus' && orient === 'landscape'
                  const compactBus = node.id === 'pebus' && isCompact
                  const classes = [
                    'arch-node-g',
                    isActive ? 'is-active' : '',
                    isSelected ? 'is-selected' : '',
                    isDim ? 'is-dim' : '',
                    isOptionalOff ? 'is-optional-off' : '',
                    isOptionalOn ? 'is-optional-on' : '',
                  ]
                    .filter(Boolean)
                    .join(' ')
                  const optionalLabel = isOptionalNode
                    ? bastionEnabled
                      ? ' (Optional fallback enabled)'
                      : ' (Optional, off by default)'
                    : ''

                  return (
                    <g
                      key={node.id}
                      className={classes}
                      data-node={node.id}
                      data-tone={node.tone}
                      transform={`translate(${box.x}, ${box.y})`}
                      role="button"
                      tabIndex={0}
                      aria-label={`${node.name} — ${node.sub}${optionalLabel}. Inspect component details.`}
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
                            y={10}
                            width={22}
                            height={22}
                          />
                          <text
                            className="arch-node-title is-bus"
                            x={38}
                            y={20}
                          >
                            Private Endpoints
                          </text>
                          <text className="arch-node-cidr" x={38} y={33}>
                            Private Subnet
                          </text>
                          {cfg.tallBusEndpoints.map((ep) => {
                            const localY = ep.y - box.y
                            return (
                              <g key={ep.label} data-tone={ep.tone}>
                                <rect
                                  className="arch-bus-row"
                                  x={10}
                                  y={localY - 12}
                                  width={box.w - 20}
                                  height={24}
                                  rx={6}
                                />
                                <circle
                                  className="arch-bus-dot"
                                  cx={22}
                                  cy={localY}
                                  r={3.5}
                                />
                                <text
                                  className="arch-node-sub is-bus"
                                  x={32}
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
                          {PE_CHIP_POSITIONS.map((chip) => (
                            <g key={chip.label} data-tone={chip.tone}>
                              <rect
                                className="arch-pe-chip"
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
                          ))}
                        </>
                      ) : narrowCard ? (
                        <>
                          <image
                            href={AZURE_ICONS[node.icon]}
                            x={(box.w - 26) / 2}
                            y={10}
                            width={26}
                            height={26}
                          />
                          <text
                            className="arch-node-title is-narrow"
                            x={box.w / 2}
                            y={50}
                            textAnchor="middle"
                          >
                            {node.shortName ?? node.name.replace('Azure ', '')}
                          </text>
                          <text
                            className="arch-node-sub is-narrow"
                            x={box.w / 2}
                            y={64}
                            textAnchor="middle"
                          >
                            {node.sub.length > 18
                              ? `${node.sub.slice(0, 17)}…`
                              : node.sub}
                          </text>
                          {box.h >= 84 && (
                            <text
                              className="arch-node-cidr is-narrow"
                              x={box.w / 2}
                              y={box.h - 10}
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
                            x={box.w - 12}
                            y={31}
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
                          <text className="arch-node-title" x={44} y={26}>
                            {node.name}
                          </text>
                          <text className="arch-node-sub" x={44} y={44}>
                            {node.sub}
                          </text>
                          <text className="arch-node-cidr" x={44} y={62}>
                            {node.cidr}
                          </text>
                        </>
                      )}

                      {isOptionalNode && (
                        <g
                          className={
                            bastionEnabled
                              ? 'arch-opt-pill is-on'
                              : 'arch-opt-pill'
                          }
                          aria-hidden="true"
                        >
                          <rect
                            className="arch-opt-pill-bg"
                            x={box.w - 38}
                            y={9}
                            width={30}
                            height={16}
                            rx={8}
                          />
                          <text
                            className="arch-opt-pill-text"
                            x={box.w - 23}
                            y={20}
                            textAnchor="middle"
                          >
                            {bastionEnabled ? 'ON' : 'OFF'}
                          </text>
                        </g>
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
          <section className="arch-panel" aria-label="Backbone telemetry">
            <div className="arch-panel-head">
              <h2 className="arch-panel-title">Backbone Telemetry</h2>
              <span className="arch-orient-tag">{pktRate} pkt/s</span>
            </div>
            <div className="arch-stat-strip">
              <div className="arch-stat-box">
                <div className="arch-stat-num" data-testid="arch-stat-packets">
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
                <div className="arch-stat-num" data-testid="arch-stat-evidence">
                  {cfg.evidenceTx}
                </div>
                <div className="arch-stat-lbl">Evidence Tx</div>
              </div>
            </div>
          </section>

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
                  {inspectedNode.optionalGroup === 'bastion'
                    ? bastionEnabled
                      ? ' · Preview ON'
                      : ' · Off by default'
                    : ''}
                </div>
              </div>
            </div>
            <dl className="arch-spec-grid">
              {Object.entries(inspectedNode.specs).map(([key, value]) => (
                <div key={key} className="arch-spec-row">
                  <dt className="arch-spec-k">{key}</dt>
                  <dd className="arch-spec-v">{value}</dd>
                </div>
              ))}
            </dl>
          </section>

          <section className="arch-panel" aria-label="Live wire stream">
            <div className="arch-panel-head">
              <h2 className="arch-panel-title">Live Wire Stream</h2>
              <span className="arch-orient-tag">Real-time hops</span>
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
        </aside>
      </div>
    </div>
  )
}
