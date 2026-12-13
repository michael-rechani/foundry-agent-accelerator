import { useCallback, useEffect, useRef, useState } from 'react'
import {
  DEFAULT_ARCH_MODE,
  DEFAULT_SCENARIO_INDEX,
  getActiveStep,
  getArchConfig,
  getLabEdges,
  getLabNodes,
  getNextStepIndex,
  getNodesForMode,
  getOrientationForWidth,
  getStepWaves,
  type ArchConfig,
  type ArchMode,
  type EdgeDef,
  type FlowTone,
  type NodeDef,
  type Orientation,
  type PlaybackSpeed,
  type ScenarioDef,
  type ScenarioStep,
} from './topology'
import type { RequestDiagnosis } from './troubleshooting'

const SVG_NS = 'http://www.w3.org/2000/svg'
const PACKET_PX_PER_SEC = 145
const MIN_HOP_DURATION_SEC = 0.42
const MAX_HOP_DURATION_SEC = 2.3
const TAIL1_PX = 7
const TAIL2_PX = 14
const MIN_STEP_DWELL_SEC = 3.6

export type WireEntry = {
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

function computeEdgeDurationSec(pathLength: number): number {
  return Math.min(
    MAX_HOP_DURATION_SEC,
    Math.max(MIN_HOP_DURATION_SEC, pathLength / PACKET_PX_PER_SEC),
  )
}

export function prefersReducedMotion(): boolean {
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

export type UseArchitectureAnimationArgs = {
  variant: 'lab' | 'standalone'
  isLab: boolean
  effectiveMode: ArchMode
  scenarioIdx: number
  stepIdx: number
  playing: boolean
  speed: PlaybackSpeed
  cfg: ArchConfig
  nodes: Record<string, NodeDef>
  edgeMap: Record<string, EdgeDef>
  scenario: ScenarioDef
  step: ScenarioStep
  activeDiagnosis: RequestDiagnosis | null
  onAdvanceStep: (nextIdx: number) => void
}

export function useArchitectureAnimation({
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
  onAdvanceStep,
}: UseArchitectureAnimationArgs) {
  const [orient, setOrient] = useState<Orientation>('landscape')
  const [totalPackets, setTotalPackets] = useState<number>(0)
  const [pktRate, setPktRate] = useState<string>('0.0')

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
    onAdvanceStep,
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
      onAdvanceStep,
    }
  })

  const registerActivePath = useCallback(
    (edgeId: string, el: SVGPathElement | null) => {
      if (el) {
        activePathRefs.current.set(edgeId, el)
      } else {
        activePathRefs.current.delete(edgeId)
      }
    },
    [],
  )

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

  const replaceWireForMode = useCallback(
    (edgeIds: string[], nextMode: ArchMode) => {
      const nextCfg = getArchConfig(nextMode)
      const nextNodes = getNodesForMode(nextMode)
      const map = Object.fromEntries(nextCfg.edges.map((e) => [e.id, e]))
      const list = edgeIds
        .map((id) => map[id])
        .filter((e): e is EdgeDef => Boolean(e))
      setWireLog(buildWireEntries(list, nextNodes, wireIdRef).slice(0, 10))
    },
    [],
  )

  const clearWireLog = useCallback(() => {
    setWireLog([])
  }, [])

  const resetStepTimer = useCallback(() => {
    stepTimerRef.current = 0
  }, [])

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

  const startDiagnosisWave = useCallback(
    (waves: string[][]) => {
      clearDynamicLayers()
      const waveSec = scheduleWaves(waves, 0)
      waveReplaySecRef.current = Math.max(1.8, waveSec + 0.7)
      spawnTimerRef.current = 0
    },
    [clearDynamicLayers, scheduleWaves],
  )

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
            cur.onAdvanceStep(nextIdx)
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

  return {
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
  }
}
