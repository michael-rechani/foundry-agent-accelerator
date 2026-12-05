import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import { AZURE_ICONS } from '../src/architecture/icons.ts'
import {
  ARCH_CONFIGS,
  BASE_NODES,
  DEFAULT_ARCH_MODE,
  LAYOUTS,
  PE_COMPACT_CHIPS,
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
  it('defines both Streamlined and Coordinator modes with 6 scenarios each', () => {
    assert.equal(DEFAULT_ARCH_MODE, 'streamlined')
    for (const mode of MODES) {
      const cfg = getArchConfig(mode)
      assert.equal(cfg.scenarios.length, 6)
      assert.ok(cfg.edges.length >= 10)
      assert.ok(cfg.defaultNode in getNodesForMode(mode))
    }
    assert.match(ARCH_CONFIGS.streamlined.scenarios[2].title, /App Router/i)
    assert.match(ARCH_CONFIGS.current.scenarios[2].title, /Coordinator/i)
  })

  it('references only valid nodes, edges, routes, and bundled SVG data-URI icons', () => {
    for (const [key, uri] of Object.entries(AZURE_ICONS)) {
      assert.ok(
        uri.startsWith('data:image/svg+xml;base64,'),
        `icon ${key} must be a base64 SVG data URI`,
      )
      assert.doesNotMatch(uri, /https?:\/\//i)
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
        }
      }
    }

    assert.equal(PE_COMPACT_CHIPS.length, 7)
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
    assert.equal(getScenario('streamlined', 6).title, scenario.title)
    assert.equal(
      getScenario('streamlined', -1).title,
      ARCH_CONFIGS.streamlined.scenarios[5].title,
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
