import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import { AZURE_ICONS } from '../src/architecture/icons.ts'
import {
  ARCH_CONFIGS,
  BASE_NODES,
  DEFAULT_ARCH_MODE,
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
} from '../src/architecture/topology.ts'
import { crumbs, viewForHash, viewHashes } from '../src/navigation.ts'

const MODES: ArchMode[] = ['streamlined', 'current']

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
  })

  it('registers #architecture in workspace navigation under Operations', () => {
    assert.equal(viewHashes.architecture, '#architecture')
    assert.equal(viewForHash('#architecture'), 'architecture')
    assert.deepEqual(crumbs.architecture, ['Operations', 'Architecture'])
  })
})
