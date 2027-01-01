import type { ReactNode, RefObject } from 'react'
import type { DependencyHealthSnapshot } from '../dependency-health'
import { AZURE_ICONS } from './icons'
import {
  LAB_LAYOUTS,
  LAB_PE_COMPACT_CHIPS,
  LAYOUTS,
  PE_COMPACT_CHIPS,
  type ArchConfig,
  type ArchMode,
  type BusEndpointDef,
  type CalloutDef,
  type EdgeDef,
  type FlowTone,
  type LayoutDef,
  type NodeDef,
  type Orientation,
  type ScenarioDef,
} from './topology'
import {
  getNodeProbeLatencyMs,
  type LiveHealthOverview,
  type RequestDiagnosis,
} from './troubleshooting'

const FLOW_TONES: readonly FlowTone[] = [
  'edge',
  'comms',
  'ai',
  'data',
  'ops',
  'dns',
]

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

export type ArchitectureSvgCanvasProps = {
  isLab: boolean
  effectiveMode: ArchMode
  orient: Orientation
  cfg: ArchConfig
  layout: LayoutDef
  nodes: Record<string, NodeDef>
  visibleEdges: readonly EdgeDef[]
  routes: Record<string, string>
  callouts: readonly CalloutDef[]
  tallBusEndpoints: readonly BusEndpointDef[]
  scenario: ScenarioDef
  activeDiagnosis: RequestDiagnosis | null
  liveOverview: LiveHealthOverview | null
  health: DependencyHealthSnapshot | null
  activeEdgeSet: Set<string>
  activeNodeSet: Set<string>
  selectedNode: string
  stageWrapRef: RefObject<HTMLDivElement | null>
  pulseLayerRef: RefObject<SVGGElement | null>
  packetLayerRef: RefObject<SVGGElement | null>
  walkthroughSlot?: ReactNode
  onRegisterActivePath: (edgeId: string, el: SVGPathElement | null) => void
  onSelectNode: (nodeId: string) => void
}

export function ArchitectureSvgCanvas({
  isLab,
  effectiveMode,
  orient,
  cfg,
  layout,
  nodes,
  visibleEdges,
  routes,
  callouts,
  tallBusEndpoints,
  scenario,
  activeDiagnosis,
  liveOverview,
  health,
  activeEdgeSet,
  activeNodeSet,
  selectedNode,
  stageWrapRef,
  pulseLayerRef,
  packetLayerRef,
  walkthroughSlot,
  onRegisterActivePath,
  onSelectNode,
}: ArchitectureSvgCanvasProps) {
  const isCompact = orient === 'portrait'
  const compactChips = isLab ? LAB_PE_CHIP_POSITIONS : PE_CHIP_POSITIONS

  return (
    <section className="arch-stage-card" aria-label="Network topology diagram">
      {walkthroughSlot}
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
          data-orient={orient}
          viewBox={layout.viewBox}
          role="img"
          aria-label={
            isLab
              ? 'Live runtime request path and troubleshooting diagram for the Lab'
              : `Interactive Azure private infrastructure diagram with illustrative traffic animation in ${effectiveMode === 'streamlined' ? 'Streamlined App Router' : 'Coordinator'} mode`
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
                    ref={(el) => onRegisterActivePath(edge.id, el)}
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
                        y: box.h <= 50 ? 24 : 29,
                      }
                    : node.id === 'workers'
                      ? {
                          x: box.w - latencyPillW - 18,
                          y: box.h <= 62 ? 7 : 8,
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
                  onClick={() => onSelectNode(node.id)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' || e.key === ' ') {
                      e.preventDefault()
                      onSelectNode(node.id)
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
                      <text className="arch-node-title is-bus" x={36} y={18}>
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
                      <text
                        className="arch-node-title"
                        x={44}
                        y={box.h <= 50 ? 20 : 24}
                      >
                        {node.name}
                      </text>
                      <text
                        className="arch-node-sub"
                        x={44}
                        y={box.h <= 50 ? 37 : 40}
                      >
                        {node.sub}
                      </text>
                      <text
                        className="arch-node-cidr"
                        x={latencyPillPos ? box.w - 20 : box.w - 12}
                        y={
                          box.h <= 50
                            ? latencyPillPos
                              ? 17
                              : 27
                            : latencyPillPos
                              ? 20
                              : 31
                        }
                        textAnchor="end"
                      >
                        {node.cidr}
                      </text>
                    </>
                  ) : (
                    <g
                      transform={
                        isLab && box.h > 84
                          ? `translate(0, ${(box.h - 84) / 2})`
                          : undefined
                      }
                    >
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
                        y={box.h <= 62 ? 21 : box.h <= 70 ? 24 : 26}
                      >
                        {node.name}
                      </text>
                      <text
                        className="arch-node-sub"
                        x={44}
                        y={box.h <= 62 ? 37 : box.h <= 70 ? 41 : 44}
                      >
                        {node.sub}
                      </text>
                      <text
                        className="arch-node-cidr"
                        x={44}
                        y={box.h <= 62 ? 52 : box.h <= 70 ? 57 : 62}
                      >
                        {node.cidr}
                      </text>
                    </g>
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
  )
}
