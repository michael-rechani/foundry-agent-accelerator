import { execSync } from 'node:child_process'
import fs from 'node:fs'
import http from 'node:http'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { type Page, expect, test } from '@playwright/test'
import { docsScreenshot, registry } from './fixtures'
import { openOverview, openWorkspace } from './helpers/chat-lab'
import {
  followLink,
  hoodSwitch,
  openLiveMap,
  openRequestLog,
  openSection,
  workspaceNav,
} from './helpers/navigation'

const FRONTEND_DIR = path.resolve(
  path.dirname(fileURLToPath(import.meta.url)),
  '..',
)
const DIST_PAGES_DIR = path.join(FRONTEND_DIR, 'dist-pages')

async function startStandalonePagesServer(): Promise<{
  url: string
  close: () => Promise<void>
}> {
  if (!fs.existsSync(path.join(DIST_PAGES_DIR, 'architecture', 'index.html'))) {
    execSync('npm run build:pages', { cwd: FRONTEND_DIR, stdio: 'pipe' })
  }
  const mimeTypes: Record<string, string> = {
    '.html': 'text/html; charset=utf-8',
    '.js': 'text/javascript; charset=utf-8',
    '.css': 'text/css; charset=utf-8',
    '.svg': 'image/svg+xml',
    '.png': 'image/png',
    '.json': 'application/json',
  }
  const server = http.createServer((req, res) => {
    const rawPath = (req.url ?? '/').split('?')[0]
    const rel =
      rawPath.replace(/^\/+/, '') + (rawPath.endsWith('/') ? 'index.html' : '')
    const filePath = path.resolve(DIST_PAGES_DIR, rel)
    if (
      !filePath.startsWith(DIST_PAGES_DIR + path.sep) ||
      !fs.existsSync(filePath)
    ) {
      res.writeHead(404)
      res.end('Not found')
      return
    }
    const ext = path.extname(filePath).toLowerCase()
    res.writeHead(200, {
      'content-type': mimeTypes[ext] ?? 'application/octet-stream',
    })
    fs.createReadStream(filePath).pipe(res)
  })
  await new Promise<void>((resolve) => {
    server.listen(0, '127.0.0.1', () => resolve())
  })
  const address = server.address()
  if (!address || typeof address === 'string') {
    throw new Error('Failed to bind standalone Pages test server')
  }
  return {
    url: `http://127.0.0.1:${address.port}/`,
    close: () =>
      new Promise<void>((resolve, reject) => {
        server.close((err) => (err ? reject(err) : resolve()))
      }),
  }
}

async function measureSvgLayout(page: Page) {
  return page.evaluate(() => {
    const doc = document.documentElement
    const svg = document.querySelector('.arch-flow-svg')
    const svgRect = svg?.getBoundingClientRect()
    const nodeBoxes = Array.from(
      document.querySelectorAll('.arch-flow-svg .arch-node-g'),
    ).map((el) => {
      const r = el.getBoundingClientRect()
      return {
        id: el.getAttribute('data-node'),
        left: r.left,
        right: r.right,
        top: r.top,
        bottom: r.bottom,
        width: r.width,
        height: r.height,
      }
    })
    let overlaps = 0
    for (let i = 0; i < nodeBoxes.length; i += 1) {
      for (let j = i + 1; j < nodeBoxes.length; j += 1) {
        const a = nodeBoxes[i]
        const b = nodeBoxes[j]
        const overlapX = Math.min(a.right, b.right) - Math.max(a.left, b.left)
        const overlapY = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top)
        if (overlapX > 2 && overlapY > 2) overlaps += 1
      }
    }
    const callouts = Array.from(
      document.querySelectorAll('.arch-flow-svg .arch-callout'),
    ).map((el) => el.getBoundingClientRect())
    let calloutNodeOverlaps = 0
    for (const c of callouts) {
      for (const n of nodeBoxes) {
        const overlapX = Math.min(c.right, n.right) - Math.max(c.left, n.left)
        const overlapY = Math.min(c.bottom, n.bottom) - Math.max(c.top, n.top)
        if (overlapX > 2 && overlapY > 2) calloutNodeOverlaps += 1
      }
    }
    let nodeTextOverlaps = 0
    for (const nodeEl of Array.from(
      document.querySelectorAll('.arch-flow-svg .arch-node-g'),
    )) {
      const texts = Array.from(nodeEl.querySelectorAll('text')).map((t) =>
        t.getBoundingClientRect(),
      )
      for (let i = 0; i < texts.length; i += 1) {
        for (let j = i + 1; j < texts.length; j += 1) {
          const a = texts[i]
          const b = texts[j]
          const overlapX = Math.min(a.right, b.right) - Math.max(a.left, b.left)
          const overlapY = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top)
          if (overlapX > 1 && overlapY > 1) nodeTextOverlaps += 1
        }
      }
    }
    return {
      horizontalOverflow: doc.scrollWidth > doc.clientWidth + 1,
      svgWidth: svgRect?.width ?? 0,
      svgHeight: svgRect?.height ?? 0,
      svgTop: svgRect?.top ?? 0,
      svgBottom: svgRect?.bottom ?? 0,
      viewportHeight: window.innerHeight,
      nodeIds: nodeBoxes.map((b) => b.id),
      nodeCount: nodeBoxes.length,
      overlaps,
      calloutNodeOverlaps,
      nodeTextOverlaps,
    }
  })
}

// Exact CSP served by workbench/app.py so browser tests catch any inline style,
// inline script, or external asset regression before it reaches Container Apps.
const LAB_CSP =
  "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"

const autoConfig = {
  agents: registry,
  auto_route: {
    enabled: true,
    id: 'auto',
    label: 'Auto-route',
    targets: ['finance-contract-control', 'document-intake'],
  },
}

async function attachStrictCspAndMonitors(page: Page) {
  const consoleErrors: string[] = []
  const pageErrors: string[] = []
  const cspViolations: string[] = []

  page.on('console', (msg) => {
    if (msg.type() === 'error') consoleErrors.push(msg.text())
  })
  page.on('pageerror', (err) => {
    pageErrors.push(err.message)
  })

  await page.addInitScript(() => {
    ;(window as unknown as { __cspViolations?: string[] }).__cspViolations = []
    document.addEventListener('securitypolicyviolation', (event) => {
      ;(
        window as unknown as { __cspViolations: string[] }
      ).__cspViolations.push(
        `${event.violatedDirective}: ${event.blockedURI || 'inline'}`,
      )
    })
  })

  await page.route('**/*', async (route) => {
    const request = route.request()
    const url = request.url()
    if (
      request.resourceType() === 'document' &&
      (url.startsWith('http://127.0.0.1') || url.startsWith('http://localhost'))
    ) {
      const response = await route.fetch()
      const headers = {
        ...response.headers(),
        'content-security-policy': LAB_CSP,
        'x-frame-options': 'DENY',
      }
      await route.fulfill({ response, headers })
      return
    }
    await route.fallback()
  })

  return {
    async expectClean(options: { allowExpectedHttp?: RegExp } = {}) {
      const recorded = await page.evaluate(
        () =>
          (window as unknown as { __cspViolations?: string[] })
            .__cspViolations ?? [],
      )
      cspViolations.push(...recorded)
      const unexpectedConsole = options.allowExpectedHttp
        ? consoleErrors.filter((line) => !options.allowExpectedHttp!.test(line))
        : consoleErrors
      expect(cspViolations, 'CSP violations').toEqual([])
      expect(unexpectedConsole, 'Console errors').toEqual([])
      expect(pageErrors, 'Page errors').toEqual([])
    },
  }
}

test('Lab Troubleshoot opens via #architecture and Operations Overview with focused live runtime path, zero clutter, and clean above-the-fold layout at 1432x776 and 1280x720', async ({
  page,
}) => {
  const monitor = await attachStrictCspAndMonitors(page)
  await page.setViewportSize({ width: 1432, height: 776 })
  await openWorkspace(page, { config: autoConfig })

  // 1) Navigate from Operations Overview jump card -> #architecture
  await openOverview(page)
  const archJump = page.getByRole('button', {
    name: /Open live troubleshooting map/,
  })
  await expect(archJump).toBeVisible()
  await archJump.click()

  await expect(page).toHaveURL(/#architecture$/)
  await expect(
    page.getByRole('navigation', { name: 'Breadcrumb' }),
  ).toContainText(/Troubleshoot\s*Live map/)
  await expect(
    workspaceNav(page).getByRole('button', {
      name: /^Live map/,
    }),
  ).toHaveAttribute('aria-current', 'page')
  await expect(
    page.getByRole('heading', {
      level: 1,
      name: 'Live Troubleshooting Map',
    }),
  ).toBeVisible()
  await expect(page.getByText('Auto-Route active in this Lab')).toBeVisible()

  // 2) Toggling Developer tools off keeps #architecture open (primary nav) and directly reachable
  await hoodSwitch(page).uncheck()
  await expect(page).toHaveURL(/#architecture$/)
  await expect(
    workspaceNav(page).getByRole('button', {
      name: /^Live map/,
    }),
  ).toHaveAttribute('aria-current', 'page')
  await followLink(page, '#chat')
  await followLink(page, '#architecture')
  await expect(page).toHaveURL(/#architecture$/)
  await expect(
    page.getByRole('heading', {
      level: 1,
      name: 'Live Troubleshooting Map',
    }),
  ).toBeVisible()

  // 3) Decluttered live diagnostic surface: no Management VNet, deploy-time boxes, Bastion, Coordinator switcher, or scripted slideshow
  for (const hiddenNode of [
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
    await expect(page.locator(`[data-node="${hiddenNode}"]`)).toHaveCount(0)
  }
  await expect(page.locator('.arch-explorer')).not.toContainText(
    /Management VNet|GitHub Actions|Private CI Runner|Azure Bastion/,
  )
  await expect(page.getByRole('button', { name: /Bastion:/ })).toHaveCount(0)
  await expect(
    page.getByRole('tablist', { name: 'Routing architecture' }),
  ).toHaveCount(0)
  await expect(
    page.getByRole('navigation', { name: 'Infrastructure traffic scenarios' }),
  ).toHaveCount(0)
  await expect(
    page.getByRole('toolbar', { name: 'Flow controls' }),
  ).toHaveCount(0)
  await expect(
    page.getByRole('heading', { name: 'Example Flow Steps', exact: true }),
  ).toHaveCount(0)
  await expect(page.locator('.arch-explorer')).not.toContainText('Illustrative')
  await expect(page.locator('.arch-trace-empty')).toContainText(
    'Send a message in Chat to trace live hops and timings here.',
  )

  // 4) Zero inline style attributes anywhere in the explorer (strict CSP)
  const inlineStyleCount = await page.evaluate(
    () => document.querySelectorAll('.arch-explorer [style]').length,
  )
  expect(inlineStyleCount).toBe(0)

  // 5) Directional arrowhead markers exist for idle + every flow tone
  const markerCheck = await page.evaluate(() => {
    const markerIds = Array.from(
      document.querySelectorAll('.arch-flow-svg defs marker'),
    ).map((m) => m.id)
    const activeWithMarker = document.querySelectorAll(
      '.arch-conduit-active[marker-end^="url(#arch-arrow-"]',
    ).length
    const idleWithMarker = document.querySelectorAll(
      '.arch-conduit-base[marker-end="url(#arch-arrow-idle)"]',
    ).length
    return { markerIds, activeWithMarker, idleWithMarker }
  })
  expect(markerCheck.markerIds).toEqual(
    expect.arrayContaining([
      'arch-arrow-idle',
      'arch-arrow-edge',
      'arch-arrow-comms',
      'arch-arrow-ai',
      'arch-arrow-data',
      'arch-arrow-ops',
      'arch-arrow-dns',
    ]),
  )
  expect(markerCheck.activeWithMarker).toBeGreaterThan(0)
  expect(markerCheck.idleWithMarker).toBeGreaterThan(0)

  // 6) Crisp non-overlapping above-the-fold SVG layout at 1432x776 and 1280x720
  for (const vp of [
    { width: 1432, height: 776 },
    { width: 1280, height: 720 },
  ]) {
    await page.setViewportSize(vp)
    await expect(page.locator('.arch-explorer')).toHaveAttribute(
      'data-orientation',
      'landscape',
    )
    const layoutCheck = await measureSvgLayout(page)
    expect(layoutCheck.horizontalOverflow, `${vp.width}x${vp.height}`).toBe(
      false,
    )
    expect(layoutCheck.nodeCount, `${vp.width}x${vp.height}`).toBe(9)
    expect(layoutCheck.overlaps, `${vp.width}x${vp.height}`).toBe(0)
    expect(layoutCheck.calloutNodeOverlaps, `${vp.width}x${vp.height}`).toBe(0)
    expect(layoutCheck.nodeTextOverlaps, `${vp.width}x${vp.height}`).toBe(0)
    expect(layoutCheck.svgWidth, `${vp.width}x${vp.height}`).toBeGreaterThan(
      550,
    )
    expect(layoutCheck.svgHeight, `${vp.width}x${vp.height}`).toBeGreaterThan(
      200,
    )
    expect(
      layoutCheck.svgBottom,
      `${vp.width}x${vp.height}`,
    ).toBeLessThanOrEqual(layoutCheck.viewportHeight)
  }

  // 7) Node click & keyboard inspection works cleanly across live runtime nodes
  await page.locator('[data-node="router"]').click()
  await expect(page.locator('.arch-inspector-name')).toHaveText(
    'Foundry Models (Work)',
  )
  await expect(page.locator('.arch-spec-grid')).toContainText(
    'terraform/model-router.tf',
  )

  const frontDoorNode = page.locator('[data-node="frontdoor"]')
  await frontDoorNode.focus()
  await page.keyboard.press('Enter')
  await expect(page.locator('.arch-inspector-name')).toHaveText(
    'Azure Front Door',
  )
  await expect(page.locator('.arch-spec-grid')).toContainText(
    'Premium_AzureFrontDoor',
  )

  const peNode = page.locator('[data-node="pebus"]')
  await peNode.focus()
  await page.keyboard.press('Space')
  await expect(page.locator('.arch-inspector-name')).toHaveText(
    'Private Endpoints',
  )
  await expect(page.locator('.arch-spec-grid')).toContainText(
    'terraform/network.tf',
  )

  await monitor.expectClean()
})

test('Standalone Pages explorer renders the 15-node runtime/platform topology without Management VNet or Bastion, with Coordinator comparison and 6-scene playback under strict CSP', async ({
  page,
}) => {
  const standalone = await startStandalonePagesServer()
  try {
    const monitor = await attachStrictCspAndMonitors(page)
    await page.emulateMedia({ reducedMotion: 'reduce' })
    await page.setViewportSize({ width: 1432, height: 776 })
    await page.goto(`${standalone.url}architecture/`)

    await expect(
      page.getByRole('heading', {
        level: 1,
        name: 'Azure Infrastructure & Traffic Flow',
      }),
    ).toBeVisible()

    // Clean 15-node topology (no Management VNet, Bastion, Jumpbox, GitHub Actions, or CI Runner)
    const layoutCheck = await measureSvgLayout(page)
    expect(layoutCheck.horizontalOverflow).toBe(false)
    expect(layoutCheck.nodeCount).toBe(15)
    expect(layoutCheck.overlaps).toBe(0)
    expect(layoutCheck.calloutNodeOverlaps).toBe(0)
    expect(layoutCheck.nodeTextOverlaps).toBe(0)
    for (const removedNode of ['github', 'runner', 'bastion', 'jumpbox']) {
      await expect(page.locator(`[data-node="${removedNode}"]`)).toHaveCount(0)
    }
    await expect(page.locator('.arch-explorer')).not.toContainText(
      /Management VNet|Azure Bastion|Jumpbox|Private CI Runner|Zero Coord/i,
    )
    await expect(page.getByRole('button', { name: /Bastion:/ })).toHaveCount(0)
    await expect(page.locator('.arch-flow-svg')).toContainText(
      'Auto-Route · Keyless RBAC',
    )
    await expect(page.locator('[data-node="aca"]')).toContainText(
      'Entra · Router · MCP',
    )

    // Reduced motion starts paused while still allowing manual Step / Play
    const playToggle = page.getByRole('button', { name: 'Play', exact: true })
    await expect(playToggle).toBeVisible()
    await expect(playToggle).toHaveAttribute('aria-pressed', 'false')

    // Mode tabs and all 6 runtime/platform scenarios stay intact in standalone mode
    const modeTabs = page.getByRole('tablist', { name: 'Routing architecture' })
    await expect(
      modeTabs.getByRole('tab', { name: /Default: App Router → Direct/ }),
    ).toHaveAttribute('aria-selected', 'true')
    const scenarioNav = page.getByRole('navigation', {
      name: 'Infrastructure traffic scenarios',
    })
    await expect(scenarioNav.getByRole('button')).toHaveCount(6)
    await expect(scenarioNav.getByRole('button').nth(2)).toContainText(
      'App Router → Direct',
    )
    await expect(scenarioNav.getByRole('button').nth(5)).toContainText(
      '5. Platform & AMPLS',
    )

    // Step through all 6 scenarios in Default mode
    for (let i = 0; i < 6; i += 1) {
      const btn = scenarioNav.getByRole('button').nth(i)
      await btn.click()
      await expect(btn).toHaveAttribute('aria-pressed', 'true')
    }

    // Switch to Reference (Coordinator) mode and back
    await modeTabs
      .getByRole('tab', { name: /Reference: Coordinator → Specialists/ })
      .click()
    await expect(
      modeTabs.getByRole('tab', {
        name: /Reference: Coordinator → Specialists/,
      }),
    ).toHaveAttribute('aria-selected', 'true')
    await expect(scenarioNav.getByRole('button').nth(2)).toContainText(
      'Chat → Coordinator → Specialists',
    )

    await modeTabs
      .getByRole('tab', { name: /Default: App Router → Direct/ })
      .click()
    await scenarioNav.getByRole('button').nth(0).click()
    const stepBtn = page.getByRole('button', { name: 'Step', exact: true })
    const hudTitleBefore = await page.locator('.arch-hud-title').textContent()
    await stepBtn.click()
    const hudTitleAfter = await page.locator('.arch-hud-title').textContent()
    expect(hudTitleAfter).not.toBe(hudTitleBefore)
    await expect(page.locator('[data-bus-ep="Foundry PE"]')).toHaveClass(
      /is-active/,
    )
    await expect(page.locator('[data-bus-ep="Cosmos DB PE"]')).not.toHaveClass(
      /is-active/,
    )

    const speedBtn = page.getByRole('button', { name: /Animation speed/ })
    await expect(speedBtn).toHaveText('1.0×')
    await speedBtn.click()
    await expect(speedBtn).toHaveText('2.0×')
    await speedBtn.click()
    await expect(speedBtn).toHaveText('0.5×')
    await speedBtn.click()
    await expect(speedBtn).toHaveText('1.0×')

    await page.getByRole('button', { name: 'Burst', exact: true }).click()
    await expect(
      page.getByRole('heading', { name: 'Example Flow Steps', exact: true }),
    ).toBeVisible()
    await expect(page.locator('.arch-wire-item').first()).toBeVisible()

    await playToggle.click()
    const pauseToggle = page.getByRole('button', { name: 'Pause', exact: true })
    await expect(pauseToggle).toHaveAttribute('aria-pressed', 'true')
    await pauseToggle.click()
    await expect(playToggle).toHaveAttribute('aria-pressed', 'false')

    const inlineStyleCount = await page.evaluate(
      () => document.querySelectorAll('.arch-explorer [style]').length,
    )
    expect(inlineStyleCount).toBe(0)
    await monitor.expectClean()
  } finally {
    await standalone.close()
  }
})

test('captures deterministic 1440x1000 Architecture Explorer docs screenshots in light and dark themes', async ({
  page,
}, testInfo) => {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await openWorkspace(page, { config: autoConfig })
  await hoodSwitch(page).uncheck()
  await page.goto('/#architecture')

  await expect(
    page.getByRole('heading', {
      level: 1,
      name: 'Live Troubleshooting Map',
    }),
  ).toBeVisible()

  await page.locator('[data-node="router"]').click()
  await expect(page.locator('.arch-inspector-name')).toHaveText(
    'Foundry Models (Work)',
  )

  await docsScreenshot(page, testInfo, 'architecture-flow.png')
  await page.emulateMedia({ colorScheme: 'dark', reducedMotion: 'reduce' })
  await docsScreenshot(page, testInfo, 'architecture-flow-dark.png')
  await page.emulateMedia({ colorScheme: 'light', reducedMotion: 'reduce' })
})

test('Live Troubleshooting Map surfaces degraded dependency checks, recovers on Run live check, and traces a failed request under strict CSP', async ({
  page,
}) => {
  const monitor = await attachStrictCspAndMonitors(page)
  const state = await openWorkspace(page, {
    config: autoConfig,
    blockedReview: true,
    health: [
      {
        status: 503,
        body: {
          status: 'degraded',
          foundry: 'unavailable',
          cosmos: 'ready',
          mcp: 'ready',
          checked_at: '2026-04-20T12:00:00Z',
          probed_live: true,
          foundry_detail: {
            elapsed_ms: 412,
            token_ms: 45,
            read_ms: 367,
            error_type: 'HttpResponseError',
            agents: [
              {
                id: 'customer-support-escalation',
                agent: 'customer-support-escalation-agent',
                kind: 'hosted',
                status: 'ready',
                elapsed_ms: 120,
              },
              {
                id: 'finance-contract-control',
                agent: 'finance-contract-control-agent',
                kind: 'hosted',
                status: 'unavailable',
                elapsed_ms: 247,
                error_type: 'HttpResponseError',
              },
            ],
          },
          cosmos_detail: { elapsed_ms: 31 },
          mcp_detail: {
            elapsed_ms: 14,
            tool_count: 10,
            knowledge_mode: 'bundled',
            search_status: 'disabled',
          },
        },
      },
      {
        status: 200,
        body: {
          status: 'ready',
          foundry: 'ready',
          cosmos: 'ready',
          mcp: 'ready',
          checked_at: '2026-04-20T12:00:10Z',
          probed_live: true,
          foundry_detail: {
            elapsed_ms: 185,
            token_ms: 30,
            read_ms: 155,
            agents: [
              {
                id: 'customer-support-escalation',
                agent: 'customer-support-escalation-agent',
                kind: 'hosted',
                status: 'ready',
                elapsed_ms: 82,
              },
              {
                id: 'finance-contract-control',
                agent: 'finance-contract-control-agent',
                kind: 'hosted',
                status: 'ready',
                elapsed_ms: 73,
              },
            ],
          },
          cosmos_detail: { elapsed_ms: 28 },
          mcp_detail: {
            elapsed_ms: 11,
            tool_count: 10,
            knowledge_mode: 'bundled',
            search_status: 'disabled',
          },
        },
      },
    ],
  })

  // Trigger a real blocked chat request (HTTP 403 + x-azure-ref) so it lands in session measurements
  await page
    .getByRole('textbox', { name: 'Message', exact: true })
    .fill('Trigger an edge block for troubleshooting trace')
  await page.getByRole('button', { name: 'Send message' }).click()
  await expect(page.locator('.chat-error')).toBeVisible()

  // Navigate to Troubleshoot via primary nav (with alert badge for failed request / degraded probe)
  await openSection(page, 'Troubleshoot')
  const troubleshootNav = workspaceNav(page).getByRole('button', {
    name: /^Live map/,
  })
  await expect(troubleshootNav.locator('.nav-alert-badge')).toBeVisible()
  await troubleshootNav.click()
  await expect(page).toHaveURL(/#architecture$/)
  await expect.poll(() => state.healthRequests).toBe(1)
  expect(state.healthUrls[0]).not.toContain('refresh=1')

  // Live probe SVG latency pills render exact measured ms with zero text overlaps
  await expect(page.locator('[data-latency-node="workers"]')).toContainText(
    '412ms',
  )
  await expect(page.locator('[data-latency-node="cosmos"]')).toContainText(
    '31ms',
  )
  await expect(page.locator('[data-latency-node="aca"]')).toContainText('14ms')
  const probeLayout = await measureSvgLayout(page)
  expect(probeLayout.nodeTextOverlaps).toBe(0)

  // No simulated slideshow panel before a request is actively traced
  await expect(
    page.getByRole('heading', { name: 'Example Flow Steps', exact: true }),
  ).toHaveCount(0)
  await expect(
    page.getByRole('heading', { name: 'Traced Request Hops', exact: true }),
  ).toHaveCount(0)

  // Degraded Foundry probe + MCP Tool Plane chip + failed edge request show in the live health bar
  const liveBar = page.locator('.arch-live-bar')
  await expect(liveBar).toHaveAttribute('data-health', 'error')
  await expect(liveBar).toContainText(/Foundry & Models/)
  await expect(liveBar).toContainText(/MCP Tool Plane/)
  await expect(liveBar).toContainText(/Front Door/)

  // Inspecting Foundry surfaces per-agent breakdown with safe error_type
  await liveBar.getByRole('button', { name: /Foundry & Models/ }).click()
  await expect(page.locator('.arch-diag-box')).toContainText(
    'Live backend probe',
  )
  await expect(page.locator('.arch-diag-box')).toContainText(
    'finance-contract-control-agent',
  )
  await expect(page.locator('.arch-diag-box')).toContainText(
    'HttpResponseError',
  )

  // Inspecting Front Door surfaces relevant recent tab requests touching that hop
  await page.locator('[data-node="frontdoor"]').click()
  await expect(page.locator('.arch-node-requests')).toContainText(
    'Recent tab requests on this hop',
  )
  await expect(page.locator('.arch-node-requests')).toContainText('Fault hop')

  // Inspecting MCP Tool Plane surfaces live tool count and knowledge mode
  await liveBar.getByRole('button', { name: /MCP Tool Plane/ }).click()
  await expect(page.locator('.arch-diag-box')).toContainText('10 tools')
  await expect(page.locator('.arch-diag-box')).toContainText('bundled')

  // Click the failed request in Recent Requests (This Tab) to trace the exact fault hop
  const traceList = page.locator('.arch-trace-list')
  await expect(traceList.locator('.arch-trace-item')).toHaveCount(1)
  await traceList.locator('.arch-trace-item').first().click()
  await expect(page.locator('.arch-hud')).toHaveClass(/is-live-trace/)
  await expect(
    page.getByRole('heading', { name: 'Traced Request Hops', exact: true }),
  ).toBeVisible()
  await expect(page.locator('.arch-orient-tag')).toContainText([
    'Inferred path',
  ])
  await expect(page.locator('.arch-hop-badge')).toContainText('EDGE HTTP 403')
  await expect(page.locator('.arch-inspector-name')).toHaveText(
    'Azure Front Door',
  )
  await expect(page.locator('.arch-diag-box')).toContainText(/Front Door WAF/)
  await expect(
    page.getByRole('button', { name: 'Copy ref', exact: true }),
  ).toHaveAttribute('title', /azure-ref-123/)

  // Exit trace hides the traced HUD and hop panel cleanly; Run live check hits ?refresh=1 and recovers Foundry
  await page.getByRole('button', { name: 'Exit trace', exact: true }).click()
  await expect(page.locator('.arch-hud')).toHaveCount(0)
  await expect(
    page.getByRole('heading', { name: 'Traced Request Hops', exact: true }),
  ).toHaveCount(0)

  await page
    .getByRole('button', { name: 'Run live check', exact: true })
    .click()
  await expect.poll(() => state.healthRequests).toBe(2)
  expect(state.healthUrls[1]).toContain('refresh=1')
  await expect(
    liveBar.getByRole('button', { name: /Foundry & Models/ }),
  ).toHaveAttribute('data-health', 'healthy')
  // Latest request was still a 403 Front Door block, so Front Door stays error
  await expect(
    liveBar.getByRole('button', { name: /Front Door/ }),
  ).toHaveAttribute('data-health', 'error')

  // Strict CSP: still zero inline styles anywhere in the live troubleshooting view
  const inlineStyleCount = await page.evaluate(
    () => document.querySelectorAll('.arch-explorer [style]').length,
  )
  expect(inlineStyleCount).toBe(0)
  await monitor.expectClean({
    allowExpectedHttp:
      /^Failed to load resource: the server responded with a status of (403|503)\b/,
  })
})

test('Live Troubleshooting Map reconciles healthy probes with earlier tab issues as warning instead of hiding them', async ({
  page,
}) => {
  await openWorkspace(page, {
    config: autoConfig,
    busyOnce: true,
    health: {
      status: 200,
      body: {
        status: 'ready',
        foundry: 'ready',
        cosmos: 'ready',
        mcp: 'ready',
        checked_at: '2026-04-20T12:00:00Z',
        probed_live: true,
        foundry_detail: { elapsed_ms: 120, token_ms: 20, read_ms: 100 },
        cosmos_detail: { elapsed_ms: 25 },
        mcp_detail: {
          elapsed_ms: 10,
          tool_count: 10,
          knowledge_mode: 'bundled',
          search_status: 'disabled',
        },
      },
    },
  })

  // First request fails with 429; retry succeeds so latest request is healthy while 1 issue remains in tab
  await page
    .getByRole('textbox', { name: 'Message', exact: true })
    .fill('First turn hits rate limit')
  await page.getByRole('button', { name: 'Send message' }).click()
  await expect(page.locator('.chat-error')).toBeVisible()
  await page.getByRole('button', { name: 'Retry', exact: true }).click()
  await expect(page.locator('.assistant-message')).toBeVisible()

  await openLiveMap(page)
  const liveBar = page.locator('.arch-live-bar')
  await expect(liveBar).toHaveAttribute('data-health', 'warning')
  await expect(liveBar).toContainText('Live probes healthy · 1 issue in tab')
  await expect(
    liveBar.getByRole('button', { name: /Foundry & Models/ }),
  ).toHaveAttribute('data-health', 'healthy')
  // Alert badge appears on the primary Troubleshoot nav item when an issue is present
  await expect(
    workspaceNav(page).locator('.nav-alert-badge .visually-hidden'),
  ).toHaveText('1 alert')
  // Observatory link stays hidden when observability_url is unset
  await expect(
    page.getByRole('link', { name: /Open Observatory/ }),
  ).toHaveCount(0)
})

test('Live Troubleshooting Map flags slow probes, diagnoses slow turns with per-stage timings, and gates Open Observatory on valid https URLs', async ({
  page,
}) => {
  const monitor = await attachStrictCspAndMonitors(page)
  const observatoryUrl = 'https://observatory.contoso.example/d/foundry-lab'
  await openWorkspace(page, {
    config: {
      ...autoConfig,
      observability_url: observatoryUrl,
    },
    elapsedMs: 16500,
    routing: {
      mode: 'auto',
      action: 'multi',
      target_agent_id: 'customer-support-escalation',
      target_label: 'Customer Support + Finance & Billing',
      target_agent_ids: [
        'customer-support-escalation',
        'finance-contract-control',
      ],
      target_labels: ['Customer Support', 'Finance & Billing'],
      fallback: false,
      triage_ms: 300,
    },
    timings: {
      total_ms: 16500,
      triage_ms: 300,
      specialist_ms: 16200,
      specialists: [
        {
          id: 'customer-support-escalation',
          label: 'Customer Support',
          elapsed_ms: 4100,
          status: 'completed',
        },
        {
          id: 'finance-contract-control',
          label: 'Finance & Billing',
          elapsed_ms: 16000,
          status: 'completed',
        },
      ],
    },
    health: {
      status: 200,
      body: {
        status: 'ready',
        foundry: 'ready',
        cosmos: 'ready',
        mcp: 'ready',
        checked_at: '2026-04-20T12:00:00Z',
        probed_live: true,
        foundry_detail: {
          elapsed_ms: 3100,
          token_ms: 40,
          read_ms: 3060,
          agents: [
            {
              id: 'customer-support-escalation',
              agent: 'customer-support-escalation-agent',
              kind: 'hosted',
              status: 'ready',
              elapsed_ms: 420,
            },
            {
              id: 'finance-contract-control',
              agent: 'finance-contract-control-agent',
              kind: 'hosted',
              status: 'ready',
              elapsed_ms: 2840,
            },
          ],
        },
        cosmos_detail: { elapsed_ms: 640 },
        mcp_detail: {
          elapsed_ms: 420,
          tool_count: 10,
          knowledge_mode: 'bundled',
          search_status: 'disabled',
        },
      },
    },
  })

  await page
    .getByRole('textbox', { name: 'Message', exact: true })
    .fill('Check SLA and invoice variance')
  await page.getByRole('button', { name: 'Send message' }).click()
  await expect(page.locator('.assistant-message')).toBeVisible()

  await openLiveMap(page)

  const liveBar = page.locator('.arch-live-bar')
  await expect(liveBar).toHaveAttribute('data-health', 'warning')
  await expect(liveBar).toContainText(/3 slow probes · 1 issue in tab/i)
  await expect(
    liveBar.getByRole('button', { name: /Foundry & Models/ }),
  ).toHaveAttribute('data-health', 'warning')
  await expect(
    liveBar.getByRole('button', { name: /Foundry & Models/ }),
  ).toContainText('Slow · 3100ms')
  await expect(
    liveBar.getByRole('button', { name: /History \(Cosmos\)/ }),
  ).toContainText('Slow · 640ms')
  await expect(
    liveBar.getByRole('button', { name: /MCP Tool Plane/ }),
  ).toContainText('Slow · 420ms')

  // Optional Observatory link renders with safe attributes when valid https URL is configured
  const obsLink = page.getByRole('link', { name: /Open Observatory/ })
  await expect(obsLink).toBeVisible()
  await expect(obsLink).toHaveAttribute('href', observatoryUrl)
  await expect(obsLink).toHaveAttribute('target', '_blank')
  await expect(obsLink).toHaveAttribute('rel', 'noopener noreferrer')

  // Inspecting Foundry shows the slow individual agent
  await liveBar.getByRole('button', { name: /Foundry & Models/ }).click()
  await expect(page.locator('.arch-diag-box')).toContainText(
    'finance-contract-control-agent',
  )
  await expect(page.locator('.arch-diag-box')).toContainText('Slow · 2840ms')

  // Slow turn appears as SLOW issue with per-stage timing in the row and full breakdown in Component Inspector
  const traceItem = page.locator('.arch-trace-list .arch-trace-item').first()
  await expect(traceItem).toContainText('SLOW')
  await expect(traceItem).toContainText('Triage 0.3s · Specialists 16.2s')
  await traceItem.click()
  await expect(page.locator('.arch-hop-badge')).toContainText('SLOW')
  const timingBox = page.locator('.arch-timing-breakdown')
  await expect(timingBox).toBeVisible()
  await expect(timingBox).toContainText('Triage')
  await expect(timingBox).toContainText('300ms')
  await expect(timingBox).toContainText('Specialists')
  await expect(timingBox).toContainText('16200ms')
  await expect(timingBox).toContainText('Finance & Billing')
  await expect(timingBox).toContainText('16000ms')

  // Zero inline styles under strict CSP
  const inlineStyleCount = await page.evaluate(
    () => document.querySelectorAll('.arch-explorer [style]').length,
  )
  expect(inlineStyleCount).toBe(0)
  await monitor.expectClean()
})

test('Live Troubleshooting Map ignores non-https observability_url values', async ({
  page,
}) => {
  await openWorkspace(page, {
    config: {
      ...autoConfig,
      observability_url: 'javascript:alert(1)',
    },
  })
  await openLiveMap(page)
  await expect(
    page.getByRole('link', { name: /Open Observatory/ }),
  ).toHaveCount(0)
})

test('Expired Entra sign-in surfaces a single Sign-in expired warning instead of 4 backend failures in Troubleshoot and Operations', async ({
  page,
}) => {
  await openWorkspace(page, {
    config: autoConfig,
    health: { status: 401, body: {} },
  })

  await openLiveMap(page)
  const liveBar = page.locator('.arch-live-bar')
  await expect(liveBar).toHaveAttribute('data-health', 'warning')
  await expect(liveBar).toContainText('Sign-in expired')
  await expect(liveBar).not.toContainText(/4 issues detected/i)
  await expect(
    liveBar.getByRole('button', { name: /Front Door/ }),
  ).toHaveAttribute('data-health', 'warning')
  for (const label of [
    /Lab Container/,
    /MCP Tool Plane/,
    /Foundry & Models/,
    /History \(Cosmos\)/,
  ]) {
    const chip = liveBar.getByRole('button', { name: label })
    await expect(chip).toHaveAttribute('data-health', 'idle')
    await expect(chip).toContainText('Unchecked')
  }
  const authBanner = page.locator('.arch-auth-banner')
  await expect(authBanner).toContainText(
    'Your Microsoft Entra sign-in session expired. Refresh the page to sign in again.',
  )
  await expect(
    authBanner.getByRole('button', { name: 'Refresh', exact: true }),
  ).toBeVisible()

  await openOverview(page)
  const opsBanner = page.locator('.operations-auth-banner')
  await expect(opsBanner).toContainText(
    'Your Microsoft Entra sign-in session expired. Refresh the page to sign in again.',
  )
  await expect(
    opsBanner.getByRole('button', { name: 'Refresh', exact: true }),
  ).toBeVisible()
})

test('Guided Fault & Flow Walkthrough, live probe latency pills, Replay wave, Copy diagnostic report, and empty-state CTA work without Developer tools', async ({
  page,
}) => {
  const monitor = await attachStrictCspAndMonitors(page)
  await page.addInitScript(() => {
    const w = window as unknown as { __copiedReports?: string[] }
    w.__copiedReports = []
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true,
      value: {
        writeText: async (text: string) => {
          w.__copiedReports?.push(text)
        },
      },
    })
  })

  await openWorkspace(page, {
    config: autoConfig,
    health: {
      status: 200,
      body: {
        status: 'ready',
        foundry: 'ready',
        cosmos: 'ready',
        mcp: 'ready',
        checked_at: '2026-04-20T12:00:00Z',
        probed_live: true,
        foundry_detail: { elapsed_ms: 480, token_ms: 60, read_ms: 420 },
        cosmos_detail: { elapsed_ms: 42 },
        mcp_detail: {
          elapsed_ms: 14,
          tool_count: 10,
          knowledge_mode: 'bundled',
          search_status: 'disabled',
        },
      },
    },
  })

  // Primary-nav Troubleshoot is directly accessible even with Developer tools turned off
  const devSwitch = hoodSwitch(page)
  if (await devSwitch.isChecked()) {
    await devSwitch.uncheck()
  }
  await expect(devSwitch).not.toBeChecked()
  await openLiveMap(page)
  await expect(page.locator('header.chat-topbar')).toContainText('Troubleshoot')
  await expect(page.locator('header.chat-topbar')).toContainText('Live map')

  // Real measured live probe latency pills appear directly on SVG nodes
  await expect(page.locator('g[data-latency-node="workers"]')).toContainText(
    '480ms',
  )
  await expect(page.locator('g[data-latency-node="cosmos"]')).toContainText(
    '42ms',
  )
  await expect(page.locator('g[data-latency-node="aca"]')).toContainText('14ms')

  // Cold empty state shows Guided Walkthrough strip and Open Chat CTA
  const walkthroughBar = page.locator('.arch-walkthrough-bar')
  await expect(walkthroughBar).toBeVisible()
  await expect(walkthroughBar.locator('.arch-service-dot')).toHaveCount(0)
  await expect(page.locator('.arch-stat-strip')).toHaveCount(0)
  await expect(
    page.getByRole('button', { name: /Open Chat to capture a real trace/ }),
  ).toBeVisible()

  const healthyBtn = walkthroughBar.getByRole('button', {
    name: /Healthy Private Flow/,
  })
  const rateLimitBtn = walkthroughBar.getByRole('button', {
    name: /429 Rate Limit/,
  })
  const pillBoxBefore = await healthyBtn.boundingBox()

  // Trigger 429 Rate Limit simulated walkthrough
  await rateLimitBtn.click()
  await expect(walkthroughBar).toHaveClass(/is-simulating/)
  await expect(rateLimitBtn).toHaveClass(/is-selected/)
  await expect(rateLimitBtn).toHaveAttribute('aria-pressed', 'true')
  const pillBoxDuring = await healthyBtn.boundingBox()
  expect(
    Math.abs((pillBoxDuring?.x ?? 0) - (pillBoxBefore?.x ?? 0)),
  ).toBeLessThan(2)
  await expect(walkthroughBar.locator('.arch-sim-badge')).toContainText(
    'Guided walkthrough',
  )
  await expect(page.locator('.arch-hud .arch-sim-badge')).toContainText(
    'Guided walkthrough',
  )
  await expect(page.locator('.arch-hud')).toContainText(
    'Microsoft Foundry model-router hit rate limits (HTTP 429)',
  )
  await expect(page.locator('[data-node="router"]')).toHaveAttribute(
    'data-health',
    'error',
  )
  const inspector = page.getByRole('region', { name: 'Component inspector' })
  await expect(inspector.locator('.arch-diag-probe-tag')).toHaveText(
    'Guided walkthrough',
  )
  await expect(inspector.locator('.arch-diag-meta')).toHaveCount(0)

  // Collapsible Infrastructure specs auto-collapses when a fault diagnosis is active
  const specs = page.locator('details.arch-specs-disclosure')
  await expect(specs).not.toHaveAttribute('open', '')
  await specs.locator('summary').click()
  await expect(specs).toHaveAttribute('open', '')

  // Replay wave and Copy diagnostic report work cleanly
  await page.getByRole('button', { name: /Replay wave/ }).click()
  await page.getByRole('button', { name: /Copy diagnostic report/ }).click()
  await expect(page.getByRole('button', { name: /Copied/ })).toBeVisible()

  const copied = await page.evaluate(
    () =>
      (window as unknown as { __copiedReports?: string[] })
        .__copiedReports?.[0] ?? '',
  )
  expect(copied).toContain('**Mode**: Guided walkthrough')
  expect(copied).toContain('**HTTP Status**: 429')
  expect(copied).toContain('rate_limited')
  expect(copied).toContain('## Recommended Checks')

  // Healthy Private Flow walkthrough shows Guided walkthrough and Example turn timings in Inspector
  await healthyBtn.click()
  await expect(healthyBtn).toHaveClass(/is-selected/)
  await expect(inspector.locator('.arch-diag-probe-tag')).toHaveText(
    'Guided walkthrough',
  )
  await expect(inspector.locator('.arch-diag-meta')).toHaveCount(0)
  await expect(inspector).toContainText('Healthy end-to-end reply')

  // Slow Specialist walkthrough isolates per-stage timings
  await walkthroughBar.getByRole('button', { name: /Slow Specialist/ }).click()
  await expect(page.locator('.arch-hud')).toContainText('Slow reply (9.4s)')
  await expect(inspector.locator('.arch-diag-probe-tag')).toHaveText(
    'Guided walkthrough',
  )
  await expect(inspector).toContainText('Triage')
  await expect(inspector).toContainText('340ms')
  await expect(inspector).toContainText('Specialist')
  await expect(inspector).toContainText('8890ms')

  // Private Auth / DNS Fault walkthrough pinpoints Private Link / RBAC node
  await walkthroughBar
    .getByRole('button', { name: /Private Auth \/ DNS Fault/ })
    .click()
  await expect(page.locator('[data-node="pebus"]')).toHaveAttribute(
    'data-health',
    'error',
  )
  await expect(inspector.locator('.arch-diag-probe-tag')).toHaveText(
    'Guided walkthrough',
  )

  // Return to live clears the simulated walkthrough
  await walkthroughBar
    .getByRole('button', { name: 'Return to live', exact: true })
    .click()
  await expect(walkthroughBar).not.toHaveClass(/is-simulating/)
  await expect(page.locator('.arch-sim-badge')).toHaveCount(0)

  // Empty-state CTA returns cleanly to Chat (#chat)
  await page
    .getByRole('button', { name: /Open Chat to capture a real trace/ })
    .click()
  await expect(
    page.getByRole('textbox', { name: 'Message', exact: true }),
  ).toBeVisible()
  await monitor.expectClean()
})

test('Copy diagnostic report stays uncopied and shows an error-tone toast when clipboard access is rejected', async ({
  page,
}) => {
  const monitor = await attachStrictCspAndMonitors(page)
  await page.addInitScript(() => {
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true,
      value: {
        writeText: async () => {
          throw new DOMException('Write permission denied.', 'NotAllowedError')
        },
      },
    })
  })

  await openWorkspace(page, { config: autoConfig })
  await openLiveMap(page)

  const copyBtn = page.getByRole('button', {
    name: 'Copy diagnostic report',
    exact: true,
  })
  await expect(copyBtn).toBeVisible()
  await copyBtn.click()

  const toast = page.locator('.chat-toast')
  await expect(toast).toBeVisible()
  await expect(toast).toHaveAttribute('data-tone', 'error')
  await expect(toast).toHaveClass(/is-error/)
  await expect(toast).toHaveAttribute('role', 'alert')
  await expect(toast).toContainText(
    'Clipboard unavailable. Copy the diagnostic report manually.',
  )
  await expect(copyBtn).toHaveText('Copy diagnostic report')
  await expect(copyBtn).not.toHaveClass(/is-copied/)
  await expect(page.getByRole('button', { name: /^Copied$/ })).toHaveCount(0)

  await monitor.expectClean()
})

test('One-click Watch this request, Diagnose on live map, and RequestLog Trace deep-link directly to the live fault or reply', async ({
  page,
}) => {
  const monitor = await attachStrictCspAndMonitors(page)
  await openWorkspace(page, { config: autoConfig })
  let calls = 0
  await page.route('**/api/reviews', async (route) => {
    calls += 1
    if (calls === 1) {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          request_id: 'req-ok-trace-1',
          status: 'completed',
          agent: 'customer-support-escalation-agent',
          text: 'Ticket escalated to Tier 2.',
          elapsed_ms: 4500,
          routing: {
            mode: 'direct',
            targets: ['customer-support-escalation'],
            reason: 'Escalation request matched support specialist.',
          },
          timings: {
            total_ms: 4500,
            triage_ms: 310,
            specialist_ms: 4080,
          },
          model_observation: {
            deployment: 'model-router',
            models: ['gpt-5-mini'],
          },
          receipts: [
            {
              tool: 'lookup_support_account',
              call_id: 'call-trace-1',
              verified: true,
              agent: 'customer-support-escalation-agent',
              output: 'Account tier: Enterprise Premier.',
            },
          ],
        }),
      })
      return
    }
    if (calls === 3) {
      await route.fulfill({
        status: 200,
        json: {
          request_id: 'req-zero-trace-3',
          status: 'completed',
          agent: 'customer-support-escalation-agent',
          text: 'Fast reply.',
          elapsed_ms: 1,
          receipts: [],
          timings: { total_ms: 0, triage_ms: 0, specialist_ms: 0 },
        },
      })
      return
    }
    await route.fulfill({
      status: 429,
      contentType: 'application/json',
      body: JSON.stringify({
        error: 'rate_limited',
        request_id: 'req-err-trace-2',
      }),
    })
  })

  // 1. Send a successful turn and click "Watch this request" on the chat reply
  await page
    .getByRole('textbox', { name: 'Message', exact: true })
    .fill('Escalate account 404 to Tier 2')
  await page.getByRole('button', { name: 'Send message' }).click()
  await expect(page.locator('.assistant-message')).toContainText(
    'Ticket escalated to Tier 2.',
  )

  // The button sits in the reply's footer, visible without opening the "Worked for" drawer.
  await page.getByRole('button', { name: 'Watch this request' }).click()
  await expect(page.locator('.arch-explorer')).toBeVisible()
  await expect(page.locator('.arch-hud')).toContainText(
    'Healthy end-to-end reply',
  )
  await expect(
    page.getByRole('button', { name: 'Copy ref', exact: true }),
  ).toHaveAttribute('title', /req-ok-trace-1/)
  await expect(page.locator('.arch-sim-badge')).toHaveCount(0)
  await expect(page.locator('.arch-hud-replay')).toContainText(
    'Packet speed is illustrative, not measured; the recorded stages below play at their recorded durations. Recorded in this tab: reply',
  )
  await expect(page.locator('.arch-hud-replay')).toContainText(
    '(Triage 0.3s · Specialist 4.1s)',
  )

  // The server-recorded stages play for their recorded durations, can be paused, and finish.
  const strip = page.locator('.arch-stage-strip')
  await expect(strip.locator('.arch-stage-row')).toHaveText([
    /Triage\s*0\.3s/,
    /Specialist\s*4\.1s/,
    /Other server time\s*0\.1s/,
  ])
  await expect(strip).toContainText(
    'Other server time has no recorded position, so it isn’t played.',
  )
  await strip.getByRole('button', { name: 'Pause stages' }).click()
  await expect(strip.getByRole('status')).toHaveText(
    /^Paused during (Triage|Specialist)\.$/,
  )
  await page.waitForTimeout(1600)
  await expect(strip.getByRole('status')).toHaveText(/^Paused during/)
  await strip.getByRole('button', { name: 'Resume stages' }).click()
  await expect(strip.getByRole('status')).toHaveText(
    'Played 4.4s of recorded stages.',
    { timeout: 10_000 },
  )
  await expect(
    strip.getByRole('button', { name: 'Play stages again' }),
  ).toBeVisible()
  expect(
    await page.evaluate(
      () => document.querySelectorAll('.arch-explorer [style]').length,
    ),
  ).toBe(0)

  // With reduced motion the stages are shown still until asked to play.
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await followLink(page, '#chat')
  await page.getByRole('button', { name: 'Watch this request' }).click()
  await expect(page.locator('.arch-hud')).toContainText(
    'Healthy end-to-end reply',
  )
  await expect(
    page.getByRole('button', { name: 'Copy ref', exact: true }),
  ).toHaveAttribute('title', /req-ok-trace-1/)
  await expect(strip.getByRole('status')).toHaveText(
    'Shown without motion. Play runs each stage for its recorded duration.',
  )
  await strip.getByRole('button', { name: 'Play at recorded speed' }).click()
  await expect(strip.getByRole('status')).toHaveText(
    'Played 4.4s of recorded stages.',
    { timeout: 10_000 },
  )
  await page.emulateMedia({ reducedMotion: 'no-preference' })

  // 2. Return to chat, trigger a 429 error, and click "Diagnose on live map"
  await followLink(page, '#chat')
  await page
    .getByRole('textbox', { name: 'Message', exact: true })
    .fill('Run second check under quota pressure')
  await page.getByRole('button', { name: 'Send message' }).click()
  await expect(page.locator('.chat-error')).toBeVisible()
  await page.getByRole('button', { name: 'Diagnose on live map' }).click()

  await expect(page.locator('.arch-hud')).toContainText(
    'Microsoft Foundry model-router hit rate limits (HTTP 429)',
  )
  await expect(page.locator('[data-node="router"]')).toHaveAttribute(
    'data-health',
    'error',
  )
  await expect(
    page.getByRole('button', { name: 'Copy ref', exact: true }),
  ).toHaveAttribute('title', /req-err-trace-2/)
  // A failed request has no stage timings, so nothing plays as if it were measured.
  await expect(page.locator('.arch-stage-missing')).toHaveText(
    'The server reported no stage timings for this request, so there is nothing to play at recorded speed.',
  )

  // 3. Open Request Log (inside Developer tools) and click "Trace" on the first (ok) row
  const devTools = hoodSwitch(page)
  if (!(await devTools.isChecked())) {
    await devTools.check()
  }
  await openRequestLog(page)
  const okRow = page.locator('table.request-log tbody tr', {
    hasText: 'req-ok-trace-1',
  })
  await okRow.getByRole('button', { name: 'Trace', exact: true }).click()

  await expect(page.locator('.arch-explorer')).toBeVisible()
  await expect(page.locator('.arch-hud')).toContainText(
    'Healthy end-to-end reply',
  )
  await expect(
    page.getByRole('button', { name: 'Copy ref', exact: true }),
  ).toHaveAttribute('title', /req-ok-trace-1/)

  await followLink(page, '#chat')
  await page
    .getByRole('textbox', { name: 'Message', exact: true })
    .fill('Check a quick reply')
  await page.getByRole('button', { name: 'Send message' }).click()
  await page
    .locator('.assistant-message', { hasText: 'Fast reply.' })
    .getByRole('button', { name: 'Watch this request' })
    .click()
  await expect(strip.getByRole('status')).toHaveText(
    'Played 0.0s of recorded stages.',
  )
  expect(
    await strip
      .locator('.arch-stage-bar')
      .evaluateAll((bars) => bars.map((bar) => bar.getAttribute('width'))),
  ).toEqual(['0', '0'])

  await monitor.expectClean({
    allowExpectedHttp:
      /^Failed to load resource: the server responded with a status of 429\b/,
  })
})
