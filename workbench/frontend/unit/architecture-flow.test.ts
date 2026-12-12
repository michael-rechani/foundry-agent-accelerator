import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import { describe, it } from 'node:test'
import { fileURLToPath } from 'node:url'
import { AZURE_ICONS } from '../src/architecture/icons.ts'
import {
  ARCH_CONFIGS,
  BASE_NODES,
  DEFAULT_ARCH_MODE,
  LAB_DEFAULT_NODE,
  LAB_EDGE_IDS,
  LAB_LANDSCAPE_ROUTES,
  LAB_LAYOUTS,
  LAB_NODE_IDS,
  LAB_PE_COMPACT_CHIPS,
  LAB_PORTRAIT_ROUTES,
  LAB_TALL_BUS_ENDPOINTS,
  LAYOUTS,
  PE_COMPACT_CHIPS,
  getActiveEdgesForMode,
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
  type Box,
} from '../src/architecture/topology.ts'
import {
  COSMOS_PROBE_SLOW_MS,
  FOUNDRY_AGENT_SLOW_MS,
  FOUNDRY_PROBE_SLOW_MS,
  MCP_PROBE_SLOW_MS,
  SLOW_TURN_MS,
  buildLiveHealthOverview,
  diagnoseMeasurement,
  getNodeDiagnostic,
  getRequestsTouchingNode,
  isIssueMeasurement,
} from '../src/architecture/troubleshooting.ts'
import type { DependencyHealthSnapshot } from '../src/dependency-health.ts'
import { crumbs, viewForHash, viewHashes } from '../src/navigation.ts'
import type { Measurement } from '../src/performance-stats.ts'

const MODES: ArchMode[] = ['streamlined', 'current']
const REPO_ROOT = path.resolve(
  path.dirname(fileURLToPath(import.meta.url)),
  '../../..',
)

type Point = { x: number; y: number }

function sampleSvgPath(d: string, curveSteps = 20): Point[] {
  const tokens = d.match(/[MLQC]|-?\d+(?:\.\d+)?/g) ?? []
  const pts: Point[] = []
  let i = 0
  let cur: Point = { x: 0, y: 0 }
  while (i < tokens.length) {
    const cmd = tokens[i]
    i += 1
    if (cmd === 'M') {
      cur = { x: Number(tokens[i]), y: Number(tokens[i + 1]) }
      i += 2
      pts.push(cur)
    } else if (cmd === 'L') {
      const next = { x: Number(tokens[i]), y: Number(tokens[i + 1]) }
      i += 2
      pts.push(next)
      cur = next
    } else if (cmd === 'Q') {
      const c = { x: Number(tokens[i]), y: Number(tokens[i + 1]) }
      const p2 = { x: Number(tokens[i + 2]), y: Number(tokens[i + 3]) }
      i += 4
      for (let s = 1; s <= curveSteps; s += 1) {
        const t = s / curveSteps
        const mt = 1 - t
        pts.push({
          x: mt * mt * cur.x + 2 * mt * t * c.x + t * t * p2.x,
          y: mt * mt * cur.y + 2 * mt * t * c.y + t * t * p2.y,
        })
      }
      cur = p2
    } else if (cmd === 'C') {
      const c1 = { x: Number(tokens[i]), y: Number(tokens[i + 1]) }
      const c2 = { x: Number(tokens[i + 2]), y: Number(tokens[i + 3]) }
      const p3 = { x: Number(tokens[i + 4]), y: Number(tokens[i + 5]) }
      i += 6
      for (let s = 1; s <= curveSteps; s += 1) {
        const t = s / curveSteps
        const mt = 1 - t
        pts.push({
          x:
            mt ** 3 * cur.x +
            3 * mt ** 2 * t * c1.x +
            3 * mt * t ** 2 * c2.x +
            t ** 3 * p3.x,
          y:
            mt ** 3 * cur.y +
            3 * mt ** 2 * t * c1.y +
            3 * mt * t ** 2 * c2.y +
            t ** 3 * p3.y,
        })
      }
      cur = p3
    }
  }
  return pts
}

function segmentIntersectsBoxInterior(
  a: Point,
  b: Point,
  box: Box,
  pad = 1.5,
): boolean {
  const x0 = box.x + pad
  const y0 = box.y + pad
  const x1 = box.x + box.w - pad
  const y1 = box.y + box.h - pad
  if (x0 >= x1 || y0 >= y1) return false
  let t0 = 0
  let t1 = 1
  const dx = b.x - a.x
  const dy = b.y - a.y
  const checks: Array<[number, number]> = [
    [-dx, a.x - x0],
    [dx, x1 - a.x],
    [-dy, a.y - y0],
    [dy, y1 - a.y],
  ]
  for (const [p, q] of checks) {
    if (Math.abs(p) < 1e-9) {
      if (q < 0) return false
    } else {
      const r = q / p
      if (p < 0) {
        if (r > t1) return false
        if (r > t0) t0 = r
      } else {
        if (r < t0) return false
        if (r < t1) t1 = r
      }
    }
  }
  return t0 < t1 - 1e-6
}

function segmentsProperlyCross(
  a1: Point,
  a2: Point,
  b1: Point,
  b2: Point,
): boolean {
  const cross = (o: Point, p: Point, q: Point) =>
    (p.x - o.x) * (q.y - o.y) - (p.y - o.y) * (q.x - o.x)
  const d1 = cross(b1, b2, a1)
  const d2 = cross(b1, b2, a2)
  const d3 = cross(a1, a2, b1)
  const d4 = cross(a1, a2, b2)
  return (
    ((d1 > 1e-6 && d2 < -1e-6) || (d1 < -1e-6 && d2 > 1e-6)) &&
    ((d3 > 1e-6 && d4 < -1e-6) || (d3 < -1e-6 && d4 > 1e-6))
  )
}

describe('architecture flow topology', () => {
  it('defines both Streamlined and Coordinator modes with 7 scenarios and 19 nodes each', () => {
    assert.equal(DEFAULT_ARCH_MODE, 'streamlined')
    for (const mode of MODES) {
      const cfg = getArchConfig(mode)
      const nodes = getNodesForMode(mode)
      assert.equal(cfg.scenarios.length, 7)
      assert.equal(Object.keys(nodes).length, 19)
      assert.ok(cfg.edges.length >= 14)
      assert.ok(cfg.defaultNode in nodes)
      for (const mgmtNode of ['github', 'runner', 'bastion', 'jumpbox']) {
        assert.ok(mgmtNode in nodes, `mode ${mode} missing ${mgmtNode}`)
      }
    }
    assert.match(ARCH_CONFIGS.streamlined.scenarios[2].title, /App Router/i)
    assert.match(ARCH_CONFIGS.current.scenarios[2].title, /Coordinator/i)
    assert.match(
      ARCH_CONFIGS.streamlined.scenarios[6].title,
      /Management VNet/i,
    )
    assert.match(ARCH_CONFIGS.current.scenarios[6].title, /Management VNet/i)
  })

  it('references only valid nodes, edges, routes, and bundled SVG data-URI icons', () => {
    for (const [key, uri] of Object.entries(AZURE_ICONS)) {
      assert.ok(
        uri.startsWith('data:image/svg+xml;base64,'),
        `icon ${key} must be a base64 SVG data URI`,
      )
      assert.doesNotMatch(uri, /https?:\/\//i)
      const decoded = Buffer.from(
        uri.slice('data:image/svg+xml;base64,'.length),
        'base64',
      ).toString('utf8')
      assert.match(
        decoded,
        /^<svg\b[^>]*xmlns="http:\/\/www\.w3\.org\/2000\/svg"/,
      )
      assert.match(decoded, /<\/svg>\s*$/)
      // Verify every opening/self-closing SVG tag contains only well-formed XML attributes
      for (const tagMatch of decoded.matchAll(
        /<([a-zA-Z][\w:-]*)(\s[^>]*)?\/?>/g,
      )) {
        const attrs = (tagMatch[2] ?? '').replace(/\/$/, '')
        const leftover = attrs
          .replace(/\s+[\w:-]+=(?:"[^"]*"|'[^']*')/g, '')
          .trim()
        assert.equal(
          leftover,
          '',
          `icon ${key} has malformed XML attributes in <${tagMatch[1]}>: ${leftover}`,
        )
      }
    }

    for (const mode of MODES) {
      const cfg = getArchConfig(mode)
      const nodes = getNodesForMode(mode)
      const edgeIds = new Set(cfg.edges.map((e) => e.id))

      for (const [id, node] of Object.entries(nodes)) {
        assert.ok(
          node.icon in AZURE_ICONS,
          `node ${id} in ${mode} references unknown icon ${node.icon}`,
        )
        assert.ok(
          id in LAYOUTS.landscape.nodes,
          `node ${id} missing from landscape layout`,
        )
        assert.ok(
          id in LAYOUTS.portrait.nodes,
          `node ${id} missing from portrait layout`,
        )
        assert.ok(
          Object.keys(node.specs).length >= 3,
          `node ${id} should list specs`,
        )
      }

      for (const edge of cfg.edges) {
        assert.ok(
          edge.from in nodes,
          `edge ${edge.id} has unknown source ${edge.from}`,
        )
        assert.ok(
          edge.to in nodes,
          `edge ${edge.id} has unknown target ${edge.to}`,
        )
        assert.ok(
          edge.id in cfg.landscapeRoutes,
          `edge ${edge.id} missing landscape route`,
        )
        assert.ok(
          edge.id in cfg.portraitRoutes,
          `edge ${edge.id} missing portrait route`,
        )
      }

      for (const scenario of cfg.scenarios) {
        assert.ok(scenario.steps.length >= 3)
        for (const step of scenario.steps) {
          assert.ok(step.edges.length >= 1)
          for (const edgeId of step.edges) {
            assert.ok(
              edgeIds.has(edgeId),
              `scenario ${scenario.title} references unknown edge ${edgeId}`,
            )
          }
          for (const nodeId of step.nodes) {
            assert.ok(
              nodeId in nodes,
              `scenario ${scenario.title} references unknown node ${nodeId}`,
            )
          }
          if (step.bastionOnOverride) {
            for (const edgeId of step.bastionOnOverride.edges) {
              assert.ok(
                edgeIds.has(edgeId),
                `bastionOnOverride in ${scenario.title} references unknown edge ${edgeId}`,
              )
            }
            for (const nodeId of step.bastionOnOverride.nodes) {
              assert.ok(
                nodeId in nodes,
                `bastionOnOverride in ${scenario.title} references unknown node ${nodeId}`,
              )
            }
          }
        }
      }
    }

    assert.equal(PE_COMPACT_CHIPS.length, 7)
  })

  it('keeps Bastion optional paths gated off by default and activates them when toggled on', () => {
    for (const mode of MODES) {
      const offEdges = getActiveEdgesForMode(mode, false).map((e) => e.id)
      const onEdges = getActiveEdgesForMode(mode, true).map((e) => e.id)
      assert.ok(!offEdges.includes('e-bastion-jump'))
      assert.ok(!offEdges.includes('e-jump-aca'))
      assert.ok(onEdges.includes('e-bastion-jump'))
      assert.ok(onEdges.includes('e-jump-aca'))

      const stepOff = getActiveStep(mode, 6, 3, false)
      const stepOn = getActiveStep(mode, 6, 3, true)
      assert.match(stepOff.badge, /NO BASTION/i)
      assert.ok(!stepOff.edges.includes('e-bastion-jump'))
      assert.match(stepOn.badge, /BASTION ON/i)
      assert.deepEqual(stepOn.edges, ['e-bastion-jump', 'e-jump-aca'])
      assert.deepEqual(stepOn.nodes, ['bastion', 'jumpbox', 'aca'])
    }
  })

  it('has zero overlapping node boxes in both landscape and portrait layouts', () => {
    for (const orientation of ['landscape', 'portrait'] as const) {
      const layout = LAYOUTS[orientation]
      for (const mode of MODES) {
        const ids = Object.keys(getNodesForMode(mode))
        for (let i = 0; i < ids.length; i += 1) {
          for (let j = i + 1; j < ids.length; j += 1) {
            const a = layout.nodes[ids[i]]
            const b = layout.nodes[ids[j]]
            const overlapX = Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x)
            const overlapY = Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y)
            assert.ok(
              overlapX <= 0 || overlapY <= 0,
              `${orientation} ${mode}: ${ids[i]} overlaps ${ids[j]}`,
            )
          }
        }
      }
    }
  })

  it('stays IP-free, CIDR-free, and subscription-GUID-free across all metadata', () => {
    const serialized = JSON.stringify({ BASE_NODES, ARCH_CONFIGS })
    assert.doesNotMatch(
      serialized,
      /\b(?:10|172\.(?:1[6-9]|2\d|3[01])|192\.168)\.\d{1,3}\.\d{1,3}(?:\/\d{1,2})?\b/,
      'topology must not embed private IPv4 addresses or CIDRs',
    )
    assert.doesNotMatch(
      serialized,
      /\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b/i,
      'topology must not embed Azure subscription or tenant GUIDs',
    )
  })

  it('wraps steps, cycles playback speed, resolves nodes, and selects orientation from width', () => {
    const scenario = getScenario('streamlined', 0)
    assert.equal(
      getActiveStep('streamlined', 0, 0).title,
      scenario.steps[0].title,
    )
    assert.equal(
      getNextStepIndex('streamlined', 0, scenario.steps.length - 1),
      0,
    )
    assert.equal(getScenario('streamlined', 7).title, scenario.title)
    assert.equal(
      getScenario('streamlined', -1).title,
      ARCH_CONFIGS.streamlined.scenarios[6].title,
    )
    assert.equal(getNextSpeed(0.5), 1.0)
    assert.equal(getNextSpeed(1.0), 2.0)
    assert.equal(getNextSpeed(2.0), 0.5)
    assert.equal(resolveSelectedNode('current', 'missing-node'), 'coordinator')
    assert.equal(resolveSelectedNode('streamlined', 'router'), 'router')
    assert.equal(getOrientationForWidth(640), 'portrait')
    assert.equal(getOrientationForWidth(1080), 'landscape')
    assert.equal(getOrientationForWidth(640, 'lab'), 'landscape')
    assert.equal(getOrientationForWidth(500, 'lab'), 'portrait')
  })

  it('registers #architecture in workspace navigation under Developer tools', () => {
    assert.equal(viewHashes.architecture, '#architecture')
    assert.equal(viewForHash('#architecture'), 'architecture')
    assert.deepEqual(crumbs.architecture, ['Developer tools', 'Troubleshoot'])
  })

  it('defines valid causal waves matching step.edges on every multi-hop step', () => {
    for (const mode of MODES) {
      const cfg = getArchConfig(mode)
      const allEdgeIds = new Set(cfg.edges.map((e) => e.id))
      for (const scenario of cfg.scenarios) {
        for (const step of scenario.steps) {
          const variants = step.bastionOnOverride
            ? [
                {
                  label: `${mode}/${scenario.id}/${step.badge}`,
                  edges: step.edges,
                  waves: step.waves,
                  resolvedWaves: getStepWaves(step),
                },
                {
                  label: `${mode}/${scenario.id}/${step.bastionOnOverride.badge}`,
                  edges: step.bastionOnOverride.edges,
                  waves: step.bastionOnOverride.waves,
                  resolvedWaves: getStepWaves({
                    ...step,
                    ...step.bastionOnOverride,
                  }),
                },
              ]
            : [
                {
                  label: `${mode}/${scenario.id}/${step.badge}`,
                  edges: step.edges,
                  waves: step.waves,
                  resolvedWaves: getStepWaves(step),
                },
              ]

          for (const variant of variants) {
            if (variant.edges.length > 1) {
              assert.ok(
                Array.isArray(variant.waves) && variant.waves.length > 0,
                `${variant.label} has multiple edges and must define explicit causal waves`,
              )
            }
            if (variant.waves) {
              const flattened: string[] = []
              for (const wave of variant.waves) {
                assert.ok(
                  wave.length > 0,
                  `${variant.label} must not contain an empty wave`,
                )
                for (const eid of wave) {
                  assert.ok(
                    allEdgeIds.has(eid),
                    `${variant.label} wave references unknown edge ${eid}`,
                  )
                  flattened.push(eid)
                }
              }
              assert.deepEqual(
                [...new Set(flattened)].sort(),
                [...new Set(variant.edges)].sort(),
                `${variant.label} waves must cover the exact set of step.edges`,
              )
            }
            assert.ok(variant.resolvedWaves.length >= 1)
          }
        }
      }

      for (const ep of cfg.tallBusEndpoints) {
        assert.ok(
          ep.edges.length > 0,
          `${mode} bus row ${ep.label} needs edges`,
        )
        for (const eid of ep.edges) {
          assert.ok(
            allEdgeIds.has(eid),
            `${mode} bus row ${ep.label} references unknown edge ${eid}`,
          )
        }
      }
    }
  })

  it('routes conduits with zero node-interior intersections and zero landscape crossings (Bastion OFF)', () => {
    for (const mode of MODES) {
      const cfg = getArchConfig(mode)
      const nodes = getNodesForMode(mode)
      const defaultEdges = getActiveEdgesForMode(mode, false)

      // Landscape: zero non-endpoint node-interior intersections + zero edge-to-edge crossings (Bastion OFF)
      const landscapePolys = new Map<string, Point[]>()
      for (const edge of cfg.edges) {
        const pts = sampleSvgPath(cfg.landscapeRoutes[edge.id])
        assert.ok(
          pts.length >= 2,
          `landscape ${mode} ${edge.id} has < 2 points`,
        )
        for (const pt of pts) {
          assert.ok(
            pt.x >= 0 &&
              pt.x <= LAYOUTS.landscape.w &&
              pt.y >= 0 &&
              pt.y <= LAYOUTS.landscape.h,
            `landscape ${mode} ${edge.id} leaves viewBox at (${pt.x}, ${pt.y})`,
          )
        }
        for (const nodeId of Object.keys(nodes)) {
          if (nodeId === edge.from || nodeId === edge.to) continue
          const box = LAYOUTS.landscape.nodes[nodeId]
          for (let i = 0; i < pts.length - 1; i += 1) {
            assert.equal(
              segmentIntersectsBoxInterior(pts[i], pts[i + 1], box),
              false,
              `landscape ${mode} ${edge.id} passes through node ${nodeId}`,
            )
          }
        }
        if (edge.optionalGroup !== 'bastion') {
          landscapePolys.set(edge.id, pts)
        }
      }

      for (let i = 0; i < defaultEdges.length; i += 1) {
        for (let j = i + 1; j < defaultEdges.length; j += 1) {
          const e1 = defaultEdges[i]
          const e2 = defaultEdges[j]
          const p1 = landscapePolys.get(e1.id)!
          const p2 = landscapePolys.get(e2.id)!
          for (let a = 0; a < p1.length - 1; a += 1) {
            for (let b = 0; b < p2.length - 1; b += 1) {
              assert.equal(
                segmentsProperlyCross(p1[a], p1[a + 1], p2[b], p2[b + 1]),
                false,
                `landscape ${mode} conduits ${e1.id} and ${e2.id} cross`,
              )
            }
          }
        }
      }

      // Portrait: zero non-endpoint node-interior intersections + comfortably inside viewBox
      for (const edge of cfg.edges) {
        const pts = sampleSvgPath(cfg.portraitRoutes[edge.id])
        assert.ok(pts.length >= 2, `portrait ${mode} ${edge.id} has < 2 points`)
        for (const pt of pts) {
          assert.ok(
            pt.x >= 8 &&
              pt.x <= LAYOUTS.portrait.w - 8 &&
              pt.y >= 8 &&
              pt.y <= LAYOUTS.portrait.h - 8,
            `portrait ${mode} ${edge.id} clips viewBox edge at (${pt.x}, ${pt.y})`,
          )
        }
        for (const nodeId of Object.keys(nodes)) {
          if (nodeId === edge.from || nodeId === edge.to) continue
          const box = LAYOUTS.portrait.nodes[nodeId]
          for (let i = 0; i < pts.length - 1; i += 1) {
            assert.equal(
              segmentIntersectsBoxInterior(pts[i], pts[i + 1], box),
              false,
              `portrait ${mode} ${edge.id} passes through node ${nodeId}`,
            )
          }
        }
      }
    }
  })

  it('cites only existing documentation and workflow files in BASE_NODES.github.specs', () => {
    const docPaths = BASE_NODES.github.specs.Docs.split('+')
      .map((entry) => entry.trim())
      .filter(Boolean)
    assert.ok(docPaths.length >= 2)
    for (const relPath of docPaths) {
      assert.ok(
        fs.existsSync(path.join(REPO_ROOT, relPath)),
        `BASE_NODES.github.specs.Docs cites missing file: ${relPath}`,
      )
    }

    const workflows = BASE_NODES.github.specs.Workflows.split(',')
      .map((entry) => entry.trim())
      .filter(Boolean)
    assert.ok(workflows.length >= 3)
    for (const wf of workflows) {
      const wfPath = path.join(REPO_ROOT, '.github/workflows', wf)
      assert.ok(
        fs.existsSync(wfPath),
        `BASE_NODES.github.specs.Workflows cites missing workflow: .github/workflows/${wf}`,
      )
    }
  })

  it('defines a compact live-runtime lab topology excluding management and deploy-time nodes with zero overlaps or crossings', () => {
    const labNodes = getLabNodes()
    const labEdges = getLabEdges()
    const labNodeIds = Object.keys(labNodes)
    const labEdgeIds = new Set(labEdges.map((e) => e.id))

    assert.deepEqual([...labNodeIds].sort(), [...LAB_NODE_IDS].sort())
    assert.equal(labNodeIds.length, 9)
    assert.equal(labEdges.length, LAB_EDGE_IDS.length)
    assert.equal(LAB_DEFAULT_NODE, 'workers')
    assert.equal(resolveLabSelectedNode('github'), 'workers')
    assert.equal(resolveLabSelectedNode('search'), 'search')
    assert.equal(LAB_TALL_BUS_ENDPOINTS.length, 3)
    assert.equal(LAB_PE_COMPACT_CHIPS.length, 3)

    // Excluded management VNet & unprobed deploy-time nodes must never appear in lab topology
    for (const excluded of [
      'github',
      'runner',
      'bastion',
      'jumpbox',
      'acr',
      'keyvault',
      'storage',
      'monitor',
      'dnsmi',
      'delegated',
    ]) {
      assert.ok(!(excluded in labNodes), `lab topology should omit ${excluded}`)
      assert.ok(
        !(excluded in LAB_LAYOUTS.landscape.nodes),
        `lab landscape layout should omit ${excluded}`,
      )
      assert.ok(
        !(excluded in LAB_LAYOUTS.portrait.nodes),
        `lab portrait layout should omit ${excluded}`,
      )
    }

    for (const orientation of ['landscape', 'portrait'] as const) {
      const layout = LAB_LAYOUTS[orientation]
      assert.deepEqual(
        layout.zones.map((z) => z.id),
        ['z-edge', 'z-work', 'z-foundry', 'z-data'],
      )
      for (let i = 0; i < labNodeIds.length; i += 1) {
        for (let j = i + 1; j < labNodeIds.length; j += 1) {
          const a = layout.nodes[labNodeIds[i]]
          const b = layout.nodes[labNodeIds[j]]
          const overlapX = Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x)
          const overlapY = Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y)
          assert.ok(
            overlapX <= 0 || overlapY <= 0,
            `lab ${orientation}: ${labNodeIds[i]} overlaps ${labNodeIds[j]}`,
          )
        }
      }
    }

    for (const ep of LAB_TALL_BUS_ENDPOINTS) {
      for (const eid of ep.edges) {
        assert.ok(labEdgeIds.has(eid), `lab bus row ${ep.label} unknown ${eid}`)
      }
    }
    for (const chip of LAB_PE_COMPACT_CHIPS) {
      for (const eid of chip.edges) {
        assert.ok(labEdgeIds.has(eid), `lab chip ${chip.label} unknown ${eid}`)
      }
    }

    // Lab landscape routes: inside viewBox, zero non-endpoint node-interior intersections, zero crossings
    const landscapePolys = new Map<string, Point[]>()
    for (const edge of labEdges) {
      const pts = sampleSvgPath(LAB_LANDSCAPE_ROUTES[edge.id])
      assert.ok(pts.length >= 2, `lab landscape ${edge.id} has < 2 points`)
      for (const pt of pts) {
        assert.ok(
          pt.x >= 0 &&
            pt.x <= LAB_LAYOUTS.landscape.w &&
            pt.y >= 0 &&
            pt.y <= LAB_LAYOUTS.landscape.h,
          `lab landscape ${edge.id} leaves viewBox at (${pt.x}, ${pt.y})`,
        )
      }
      for (const nodeId of labNodeIds) {
        if (nodeId === edge.from || nodeId === edge.to) continue
        const box = LAB_LAYOUTS.landscape.nodes[nodeId]
        for (let i = 0; i < pts.length - 1; i += 1) {
          assert.equal(
            segmentIntersectsBoxInterior(pts[i], pts[i + 1], box),
            false,
            `lab landscape ${edge.id} passes through node ${nodeId}`,
          )
        }
      }
      landscapePolys.set(edge.id, pts)
    }

    for (let i = 0; i < labEdges.length; i += 1) {
      for (let j = i + 1; j < labEdges.length; j += 1) {
        const p1 = landscapePolys.get(labEdges[i].id)!
        const p2 = landscapePolys.get(labEdges[j].id)!
        for (let a = 0; a < p1.length - 1; a += 1) {
          for (let b = 0; b < p2.length - 1; b += 1) {
            assert.equal(
              segmentsProperlyCross(p1[a], p1[a + 1], p2[b], p2[b + 1]),
              false,
              `lab landscape conduits ${labEdges[i].id} and ${labEdges[j].id} cross`,
            )
          }
        }
      }
    }

    // Lab portrait routes: comfortably inside viewBox and zero non-endpoint node-interior intersections
    for (const edge of labEdges) {
      const pts = sampleSvgPath(LAB_PORTRAIT_ROUTES[edge.id])
      assert.ok(pts.length >= 2, `lab portrait ${edge.id} has < 2 points`)
      for (const pt of pts) {
        assert.ok(
          pt.x >= 6 &&
            pt.x <= LAB_LAYOUTS.portrait.w - 6 &&
            pt.y >= 6 &&
            pt.y <= LAB_LAYOUTS.portrait.h - 6,
          `lab portrait ${edge.id} clips viewBox edge at (${pt.x}, ${pt.y})`,
        )
      }
      for (const nodeId of labNodeIds) {
        if (nodeId === edge.from || nodeId === edge.to) continue
        const box = LAB_LAYOUTS.portrait.nodes[nodeId]
        for (let i = 0; i < pts.length - 1; i += 1) {
          assert.equal(
            segmentIntersectsBoxInterior(pts[i], pts[i + 1], box),
            false,
            `lab portrait ${edge.id} passes through node ${nodeId}`,
          )
        }
      }
    }
  })
})

describe('live troubleshooting diagnostics', () => {
  const readyHealth: DependencyHealthSnapshot = {
    checkedAt: 1_700_000_000_000,
    loading: false,
    error: false,
    data: { status: 'ready', foundry: 'ready', cosmos: 'ready' },
  }

  function makeMeasurement(overrides: Partial<Measurement>): Measurement {
    return {
      id: 'm-1',
      at: 1_700_000_001_000,
      agent: 'Purchasing & Orders',
      duration: 2100,
      outcome: 'completed',
      ...overrides,
    }
  }

  it('reports healthy live checks when Foundry and Cosmos are ready with no failing requests', () => {
    const overview = buildLiveHealthOverview(readyHealth, [], 'streamlined')
    assert.equal(overview.status, 'healthy')
    assert.equal(overview.issueCount, 0)
    assert.equal(overview.nodeStatus.frontdoor, 'healthy')
    assert.equal(overview.nodeStatus.aca, 'healthy')
    assert.equal(overview.nodeStatus.pebus, 'healthy')
    assert.equal(overview.nodeStatus.workers, 'healthy')
    assert.equal(overview.nodeStatus.cosmos, 'healthy')
  })

  it('flags degraded Foundry probes on Private Endpoint and worker nodes', () => {
    const degraded: DependencyHealthSnapshot = {
      ...readyHealth,
      data: { status: 'degraded', foundry: 'degraded', cosmos: 'ready' },
    }
    const overview = buildLiveHealthOverview(degraded, [], 'streamlined')
    assert.equal(overview.status, 'error')
    assert.equal(overview.issueCount, 1)
    assert.equal(overview.nodeStatus.workers, 'error')
    assert.equal(overview.nodeStatus.pebus, 'warning')
    assert.equal(overview.nodeStatus.cosmos, 'healthy')
  })

  it('pinpoints edge WAF 403, Private Link 503, content filter, and unverified tool calls on valid topology edges', () => {
    const wafDiag = diagnoseMeasurement(
      makeMeasurement({
        outcome: 'failed',
        httpStatus: 403,
        errorCode: 'request_not_allowed',
        reference: 'azure-ref-403',
        message: 'Blocked at edge',
      }),
      'streamlined',
    )
    assert.equal(wafDiag.faultNodeId, 'frontdoor')
    assert.equal(wafDiag.status, 'error')
    assert.deepEqual(wafDiag.activeEdges, ['e-client-afd'])

    const peDiag = diagnoseMeasurement(
      makeMeasurement({
        outcome: 'failed',
        httpStatus: 503,
        errorCode: 'backend_unavailable',
        message: 'Could not reach Foundry',
      }),
      'streamlined',
    )
    assert.equal(peDiag.faultNodeId, 'pebus')
    assert.ok(peDiag.activeEdges.includes('e-aca-pe'))
    assert.ok(peDiag.activeEdges.includes('e-pe-work'))

    const filterDiag = diagnoseMeasurement(
      makeMeasurement({
        outcome: 'failed',
        errorCode: 'content_filtered',
      }),
      'current',
    )
    assert.equal(filterDiag.faultNodeId, 'router')
    assert.equal(filterDiag.status, 'warning')

    const toolWarn = makeMeasurement({
      outcome: 'completed',
      toolCount: 2,
      failedTools: ['calculate_bulk_quote'],
    })
    assert.equal(isIssueMeasurement(toolWarn), true)
    const toolDiag = diagnoseMeasurement(toolWarn, 'streamlined')
    assert.equal(toolDiag.status, 'warning')
    assert.equal(toolDiag.faultNodeId, 'workers')
    assert.match(toolDiag.detail, /calculate_bulk_quote/)

    // Every diagnosed active edge and wave must exist in the selected mode's topology
    for (const mode of MODES) {
      const validEdges = new Set(getArchConfig(mode).edges.map((e) => e.id))
      for (const sample of [
        makeMeasurement({ routedViaAuto: true, routedTarget: 'Purchasing' }),
        makeMeasurement({
          outcome: 'failed',
          errorCode: 'backend_unavailable',
        }),
        makeMeasurement({
          outcome: 'failed',
          httpStatus: 429,
          errorCode: 'busy',
        }),
        makeMeasurement({ outcome: 'timed-out', errorCode: 'timeout' }),
      ]) {
        const diag = diagnoseMeasurement(sample, mode)
        for (const eid of diag.activeEdges) {
          assert.ok(
            validEdges.has(eid),
            `${mode} diagnosis referenced unknown edge ${eid}`,
          )
        }
        for (const wave of diag.waves) {
          for (const eid of wave) {
            assert.ok(
              validEdges.has(eid),
              `${mode} diagnosis wave referenced unknown edge ${eid}`,
            )
          }
        }
      }
    }

    const overview = buildLiveHealthOverview(
      readyHealth,
      [toolWarn],
      'streamlined',
    )
    const nodeDiag = getNodeDiagnostic('workers', overview, toolDiag)
    assert.equal(nodeDiag.status, 'warning')
    assert.match(nodeDiag.summary, /tool check failed/i)
    assert.ok(nodeDiag.checks.length >= 2)
  })

  it('classifies server 504 timeout and 502 incomplete_response on hosted agents with exact outbound edges, and marks preview mode off', () => {
    const serverTimeout = diagnoseMeasurement(
      makeMeasurement({
        outcome: 'timed-out',
        httpStatus: 504,
        errorCode: 'timeout',
        routedViaAuto: false,
      }),
      'streamlined',
    )
    assert.equal(serverTimeout.faultNodeId, 'workers')
    assert.equal(serverTimeout.badge, 'TIMEOUT')
    assert.equal(
      serverTimeout.activeEdges[serverTimeout.activeEdges.length - 1],
      'e-work-rtr',
    )
    assert.ok(!serverTimeout.activeEdges.includes('e-rtr-work'))

    const incomplete = diagnoseMeasurement(
      makeMeasurement({
        outcome: 'failed',
        httpStatus: 502,
        errorCode: 'incomplete_response',
        routedViaAuto: true,
      }),
      'streamlined',
    )
    assert.equal(incomplete.faultNodeId, 'workers')
    assert.equal(incomplete.badge, 'AGENT ERROR')
    assert.equal(
      incomplete.activeEdges[incomplete.activeEdges.length - 1],
      'e-work-rtr',
    )

    const stoppedAuto = diagnoseMeasurement(
      makeMeasurement({ outcome: 'stopped', routedViaAuto: true }),
      'streamlined',
    )
    assert.equal(
      stoppedAuto.activeEdges[stoppedAuto.activeEdges.length - 1],
      'e-pe-work',
    )

    const stoppedCurrent = diagnoseMeasurement(
      makeMeasurement({ outcome: 'stopped' }),
      'current',
    )
    assert.equal(
      stoppedCurrent.activeEdges[stoppedCurrent.activeEdges.length - 1],
      'e-coord-work',
    )

    const previewOverview = buildLiveHealthOverview(
      {
        ...readyHealth,
        data: { status: 'disabled', foundry: 'disabled', cosmos: 'disabled' },
      },
      [],
      'streamlined',
    )
    assert.equal(previewOverview.status, 'off')
    assert.equal(previewOverview.label, 'Preview only')
    assert.equal(previewOverview.nodeStatus.pebus, 'off')
    assert.equal(previewOverview.nodeStatus.dnsmi, 'off')
  })

  it('surfaces MCP tool plane, probe latencies, per-agent Foundry breakdown, and probed vs inferred vs unprobed diagnostics', () => {
    const detailedHealth: DependencyHealthSnapshot = {
      checkedAt: 1_700_000_000_000,
      loading: false,
      error: false,
      data: {
        status: 'ready',
        foundry: 'ready',
        cosmos: 'ready',
        mcp: 'ready',
        checkedAt: '2026-04-17T14:32:00Z',
        probedLive: true,
        foundryDetail: {
          elapsedMs: 142,
          tokenMs: 38,
          readMs: 104,
          agents: [
            {
              id: 'finance-contract-control',
              agent: 'finance-contract-control-agent',
              kind: 'hosted',
              status: 'ready',
              elapsedMs: 52,
            },
            {
              id: 'document-intake',
              agent: 'document-intake-agent',
              kind: 'hosted',
              status: 'ready',
              elapsedMs: 49,
            },
          ],
        },
        cosmosDetail: { elapsedMs: 19 },
        mcpDetail: {
          elapsedMs: 11,
          toolCount: 10,
          knowledgeMode: 'azure_ai_search',
          searchStatus: 'ready',
          searchMs: 8,
        },
      },
    }

    const overview = buildLiveHealthOverview(detailedHealth, [], 'streamlined')
    const chipMap = Object.fromEntries(overview.services.map((s) => [s.id, s]))
    assert.equal(chipMap.foundry.statusLabel, 'Healthy · 142ms')
    assert.equal(chipMap.cosmos.statusLabel, 'Healthy · 19ms')
    assert.equal(chipMap.mcp.statusLabel, 'Healthy · 11ms')
    assert.equal(chipMap.mcp.nodeId, 'aca')
    assert.equal(chipMap.edge.probeKind, 'inferred')
    assert.equal(chipMap.lab.probeKind, 'inferred')
    assert.equal(overview.nodeStatus.search, 'healthy')

    const foundryDiag = getNodeDiagnostic('workers', overview, null)
    assert.equal(foundryDiag.probeKind, 'probed')
    assert.match(foundryDiag.probeMeta ?? '', /142ms total/)
    assert.equal(foundryDiag.agentProbes?.length, 2)

    const edgeDiag = getNodeDiagnostic('frontdoor', overview, null)
    assert.equal(edgeDiag.probeKind, 'inferred')
    assert.match(edgeDiag.summary, /browser session/i)

    const acaDiag = getNodeDiagnostic('aca', overview, null)
    assert.equal(acaDiag.probeKind, 'inferred')
    assert.match(acaDiag.summary, /10 tools/)
    assert.match(acaDiag.probeMeta ?? '', /10 MCP tools/)

    const acrDiag = getNodeDiagnostic('acr', overview, null)
    assert.equal(acrDiag.probeKind, 'unprobed')
    assert.equal(acrDiag.statusLabel, 'No live probe')
  })

  it('does not claim all checks are healthy when an earlier request in the tab failed before a later success', () => {
    const failedEarlier = makeMeasurement({
      id: 'm-fail',
      outcome: 'failed',
      httpStatus: 403,
      errorCode: 'request_not_allowed',
    })
    const laterSuccess = makeMeasurement({
      id: 'm-ok',
      outcome: 'completed',
    })
    const overview = buildLiveHealthOverview(
      readyHealth,
      [failedEarlier, laterSuccess],
      'streamlined',
    )
    assert.equal(overview.status, 'warning')
    assert.equal(overview.tabIssueCount, 1)
    assert.equal(overview.issueCount, 1)
    assert.match(overview.label, /Live probes healthy · 1 issue in tab/i)
  })

  it('calibrates slowness thresholds without false alarms on normal cold probes and flags slow probes clearly', () => {
    assert.equal(FOUNDRY_PROBE_SLOW_MS, 3500)
    assert.equal(FOUNDRY_AGENT_SLOW_MS, 2500)
    assert.equal(COSMOS_PROBE_SLOW_MS, 500)
    assert.equal(MCP_PROBE_SLOW_MS, 300)
    assert.equal(SLOW_TURN_MS, 15000)

    // Normal cold probe (~2.9s total, ~2.3s single agent) remains healthy.
    const coldNormal: DependencyHealthSnapshot = {
      ...readyHealth,
      data: {
        status: 'ready',
        foundry: 'ready',
        cosmos: 'ready',
        mcp: 'ready',
        foundryDetail: {
          elapsedMs: 2900,
          agents: [
            {
              id: 'customer-support-escalation',
              agent: 'customer-support-escalation-agent',
              kind: 'hosted',
              status: 'ready',
              elapsedMs: 2300,
            },
          ],
        },
        cosmosDetail: { elapsedMs: 499 },
        mcpDetail: { elapsedMs: 299, toolCount: 10, knowledgeMode: 'bundled' },
      },
    }
    const coldOverview = buildLiveHealthOverview(coldNormal, [], 'streamlined')
    assert.equal(coldOverview.status, 'healthy')
    assert.equal(coldOverview.issueCount, 0)

    // Single slow Foundry agent (>= 2500ms), slow Cosmos (>= 500ms), slow MCP (>= 300ms).
    const slowHealth: DependencyHealthSnapshot = {
      ...readyHealth,
      data: {
        status: 'ready',
        foundry: 'ready',
        cosmos: 'ready',
        mcp: 'ready',
        foundryDetail: {
          elapsedMs: 3100,
          agents: [
            {
              id: 'customer-support-escalation',
              agent: 'customer-support-escalation-agent',
              kind: 'hosted',
              status: 'ready',
              elapsedMs: 420,
            },
            {
              id: 'finance-contract-control',
              agent: 'finance-contract-control-agent',
              kind: 'hosted',
              status: 'ready',
              elapsedMs: 2840,
            },
          ],
        },
        cosmosDetail: { elapsedMs: 640 },
        mcpDetail: { elapsedMs: 420, toolCount: 10, knowledgeMode: 'bundled' },
      },
    }
    const slowOverview = buildLiveHealthOverview(slowHealth, [], 'streamlined')
    const chipMap = Object.fromEntries(
      slowOverview.services.map((s) => [s.id, s]),
    )
    assert.equal(slowOverview.status, 'warning')
    assert.match(slowOverview.label, /3 slow live probes/i)
    assert.equal(chipMap.foundry.status, 'warning')
    assert.equal(chipMap.foundry.statusLabel, 'Slow · 3100ms')
    assert.equal(chipMap.cosmos.status, 'warning')
    assert.equal(chipMap.cosmos.statusLabel, 'Slow · 640ms')
    assert.equal(chipMap.mcp.status, 'warning')
    assert.equal(chipMap.mcp.statusLabel, 'Slow · 420ms')
    assert.equal(slowOverview.nodeStatus.workers, 'warning')
    assert.equal(slowOverview.nodeStatus.cosmos, 'warning')
    assert.equal(slowOverview.nodeStatus.aca, 'warning')

    const workersDiag = getNodeDiagnostic('workers', slowOverview, null)
    assert.equal(workersDiag.status, 'warning')
    assert.equal(workersDiag.statusLabel, 'Slow · 2840ms')
    assert.match(workersDiag.summary, /finance-contract-control-agent/)
    assert.match(workersDiag.summary, /Slow · 2840ms/)
    assert.ok(
      workersDiag.checks.some((c) =>
        /cold start|Foundry Tracing|Azure Monitor/i.test(c),
      ),
    )

    const cosmosDiag = getNodeDiagnostic('cosmos', slowOverview, null)
    assert.equal(cosmosDiag.status, 'warning')
    assert.equal(cosmosDiag.statusLabel, 'Slow · 640ms')

    const acaDiag = getNodeDiagnostic('aca', slowOverview, null)
    assert.equal(acaDiag.status, 'warning')
    assert.equal(acaDiag.statusLabel, 'Slow · 420ms')

    // Total Foundry probe >= 3500ms even when no single agent hits 2500ms.
    const slowFoundryTotal = buildLiveHealthOverview(
      {
        ...readyHealth,
        data: {
          status: 'ready',
          foundry: 'ready',
          cosmos: 'ready',
          foundryDetail: { elapsedMs: 3800 },
        },
      },
      [],
      'streamlined',
    )
    assert.equal(slowFoundryTotal.status, 'warning')
    assert.equal(slowFoundryTotal.nodeStatus.workers, 'warning')
    assert.equal(
      slowFoundryTotal.services.find((s) => s.id === 'foundry')?.statusLabel,
      'Slow · 3800ms',
    )
  })

  it('diagnoses slow completed turns with per-stage timing breakdown, faultNodeId, and issue count reconciliation', () => {
    // 1) Specialist-dominated multi-specialist slow turn -> faultNodeId = 'workers'
    const slowMulti = makeMeasurement({
      id: 'm-slow-multi',
      duration: 16500,
      routedViaAuto: true,
      routedTarget: 'Customer Support + Finance & Billing',
      timings: {
        totalMs: 16500,
        triageMs: 300,
        specialistMs: 16200,
        specialists: [
          {
            id: 'customer-support-escalation',
            label: 'Customer Support',
            elapsedMs: 4100,
            status: 'completed',
          },
          {
            id: 'finance-contract-control',
            label: 'Finance & Billing',
            elapsedMs: 16000,
            status: 'completed',
          },
        ],
      },
    })
    assert.equal(isIssueMeasurement(slowMulti), true)
    const multiDiag = diagnoseMeasurement(slowMulti, 'streamlined')
    assert.equal(multiDiag.status, 'warning')
    assert.equal(multiDiag.badge, 'SLOW')
    assert.equal(multiDiag.headline, 'Slow reply (16.5s)')
    assert.equal(multiDiag.faultNodeId, 'workers')
    assert.match(multiDiag.detail, /Triage 0\.3s · Specialists 16\.2s/)
    assert.match(multiDiag.detail, /slowest: Finance & Billing 16\.0s/)

    const multiOverview = buildLiveHealthOverview(
      readyHealth,
      [slowMulti],
      'streamlined',
    )
    assert.equal(multiOverview.status, 'warning')
    assert.equal(multiOverview.tabIssueCount, 1)
    assert.equal(multiOverview.issueCount, 1)

    // 2) Triage-dominated slow turn (triageMs >= 3000 and >= half the turn) -> faultNodeId = 'triage'
    const slowTriage = makeMeasurement({
      id: 'm-slow-triage',
      duration: 16000,
      routedViaAuto: true,
      routedTarget: 'Document Assistant',
      timings: {
        totalMs: 16000,
        triageMs: 9200,
        specialistMs: 6800,
      },
    })
    const triageDiag = diagnoseMeasurement(slowTriage, 'streamlined')
    assert.equal(triageDiag.status, 'warning')
    assert.equal(triageDiag.badge, 'SLOW')
    assert.equal(triageDiag.faultNodeId, 'triage')
    assert.match(triageDiag.detail, /Triage 9\.2s · Specialist 6\.8s/)

    const triageOverview = buildLiveHealthOverview(
      readyHealth,
      [slowTriage],
      'streamlined',
    )
    assert.equal(triageOverview.nodeStatus.triage, 'warning')
  })

  it('maps every live streamlined diagnosis onto visible lab runtime nodes/edges and indexes recent requests per hop', () => {
    const validLabNodes = new Set<string>(LAB_NODE_IDS)
    const validLabEdges = new Set<string>(LAB_EDGE_IDS)

    const samples: Array<{
      label: string
      measurement: Measurement
      expectedFault: string | null
    }> = [
      {
        label: 'normal auto-route turn',
        measurement: makeMeasurement({
          id: 'm-ok',
          routedViaAuto: true,
          routedTarget: 'Document Assistant',
        }),
        expectedFault: null,
      },
      {
        label: 'WAF 403',
        measurement: makeMeasurement({
          id: 'm-403',
          outcome: 'failed',
          httpStatus: 403,
          errorCode: 'request_not_allowed',
        }),
        expectedFault: 'frontdoor',
      },
      {
        label: 'Private Link 503',
        measurement: makeMeasurement({
          id: 'm-503',
          outcome: 'failed',
          httpStatus: 503,
          errorCode: 'backend_unavailable',
        }),
        expectedFault: 'pebus',
      },
      {
        label: 'Cosmos history error',
        measurement: makeMeasurement({
          id: 'm-cosmos',
          outcome: 'failed',
          httpStatus: 503,
          errorCode: 'cosmos_unavailable',
        }),
        expectedFault: 'cosmos',
      },
      {
        label: 'Triage routing error',
        measurement: makeMeasurement({
          id: 'm-triage',
          outcome: 'failed',
          httpStatus: 502,
          errorCode: 'triage_error',
          routedViaAuto: true,
        }),
        expectedFault: 'triage',
      },
      {
        label: 'Knowledge / AI Search tool error',
        measurement: makeMeasurement({
          id: 'm-search-tool',
          outcome: 'completed',
          failedTools: ['search_knowledge_base'],
        }),
        expectedFault: 'search',
      },
      {
        label: 'MCP tool error',
        measurement: makeMeasurement({
          id: 'm-mcp-tool',
          outcome: 'completed',
          failedTools: ['mcp_list_orders'],
        }),
        expectedFault: 'aca',
      },
      {
        label: 'Specialist tool error',
        measurement: makeMeasurement({
          id: 'm-spec-tool',
          outcome: 'completed',
          failedTools: ['calculate_bulk_quote'],
        }),
        expectedFault: 'workers',
      },
      {
        label: 'Rate limit 429',
        measurement: makeMeasurement({
          id: 'm-429',
          outcome: 'failed',
          httpStatus: 429,
          errorCode: 'busy',
        }),
        expectedFault: 'aca',
      },
      {
        label: 'Content filter / model safety',
        measurement: makeMeasurement({
          id: 'm-filter',
          outcome: 'failed',
          errorCode: 'content_filtered',
        }),
        expectedFault: 'router',
      },
      {
        label: 'Timeout 504',
        measurement: makeMeasurement({
          id: 'm-504',
          outcome: 'timed-out',
          httpStatus: 504,
          errorCode: 'timeout',
        }),
        expectedFault: 'workers',
      },
    ]

    for (const { label, measurement, expectedFault } of samples) {
      const diag = diagnoseMeasurement(measurement, 'streamlined')
      assert.equal(
        diag.faultNodeId,
        expectedFault,
        `${label}: expected faultNodeId ${expectedFault}, got ${diag.faultNodeId}`,
      )
      if (diag.faultNodeId) {
        assert.ok(
          validLabNodes.has(diag.faultNodeId),
          `${label}: faultNodeId ${diag.faultNodeId} hidden in lab`,
        )
      }
      for (const nid of diag.activeNodes) {
        assert.ok(
          validLabNodes.has(nid),
          `${label}: activeNode ${nid} hidden in lab`,
        )
      }
      for (const eid of diag.activeEdges) {
        assert.ok(
          validLabEdges.has(eid),
          `${label}: activeEdge ${eid} hidden in lab`,
        )
      }
      for (const wave of diag.waves) {
        for (const eid of wave) {
          assert.ok(
            validLabEdges.has(eid),
            `${label}: wave edge ${eid} hidden in lab`,
          )
        }
      }
    }

    // Slow AI Search probe surfaces warning on search node
    const slowSearchOverview = buildLiveHealthOverview(
      {
        ...readyHealth,
        data: {
          status: 'ready',
          foundry: 'ready',
          cosmos: 'ready',
          mcp: 'ready',
          mcpDetail: {
            elapsedMs: 120,
            toolCount: 10,
            knowledgeMode: 'azure_ai_search',
            searchStatus: 'ready',
            searchMs: 360,
          },
        },
      },
      [],
      'streamlined',
    )
    assert.equal(slowSearchOverview.nodeStatus.search, 'warning')

    // getRequestsTouchingNode surfaces matching recent requests with fault-hop accuracy
    const allMeasurements = samples.map((s) => s.measurement)
    const searchHits = getRequestsTouchingNode(
      'search',
      allMeasurements,
      'streamlined',
    )
    assert.equal(searchHits.length, 1)
    assert.equal(searchHits[0].measurement.id, 'm-search-tool')
    assert.equal(searchHits[0].isFaultHop, true)

    const edgeHits = getRequestsTouchingNode(
      'frontdoor',
      allMeasurements,
      'streamlined',
      3,
    )
    assert.equal(edgeHits.length, 3)
  })
})
