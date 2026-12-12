import { type Page, expect, test } from '@playwright/test'
import { docsScreenshot, registry } from './fixtures'
import { openOverview, openWorkspace } from './helpers/chat-lab'
import { followLink, hoodSwitch, workspaceNav } from './helpers/navigation'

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

test('Architecture explorer opens via #architecture, Operations sidebar, and Operations Overview card with zero CSP violations', async ({
  page,
}) => {
  const monitor = await attachStrictCspAndMonitors(page)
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
  ).toContainText(/Developer tools\s*Troubleshoot/)
  await expect(
    workspaceNav(page).getByRole('button', {
      name: 'Troubleshoot',
      exact: true,
    }),
  ).toHaveAttribute('aria-current', 'page')
  await expect(
    page.getByRole('heading', {
      level: 1,
      name: 'Live Troubleshooting Map',
    }),
  ).toBeVisible()
  await expect(page.getByText('Auto-Route active in this Lab')).toBeVisible()

  // 2) Toggling Developer tools off returns to #chat while #architecture stays directly reachable via URL hash
  await hoodSwitch(page).uncheck()
  await expect(page).toHaveURL(/#chat$/)
  await followLink(page, '#architecture')
  await expect(page).toHaveURL(/#architecture$/)
  await expect(
    page.getByRole('heading', {
      level: 1,
      name: 'Live Troubleshooting Map',
    }),
  ).toBeVisible()

  // 3) Zero inline style attributes anywhere in the explorer (strict CSP)
  const inlineStyleCount = await page.evaluate(
    () => document.querySelectorAll('.arch-explorer [style]').length,
  )
  expect(inlineStyleCount).toBe(0)

  // 3b) Directional arrowhead markers exist for idle + every flow tone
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

  // 4) Zero horizontal overflow and well-formed SVG viewBox
  const layoutCheck = await page.evaluate(() => {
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
    return {
      horizontalOverflow: doc.scrollWidth > doc.clientWidth + 1,
      svgWidth: svgRect?.width ?? 0,
      svgHeight: svgRect?.height ?? 0,
      nodeCount: nodeBoxes.length,
      overlaps,
    }
  })
  expect(layoutCheck.horizontalOverflow).toBe(false)
  expect(layoutCheck.svgWidth).toBeGreaterThan(500)
  expect(layoutCheck.svgHeight).toBeGreaterThan(300)
  expect(layoutCheck.nodeCount).toBe(19)
  expect(layoutCheck.overlaps).toBe(0)

  await monitor.expectClean()
})

test('supports Streamlined vs Coordinator modes, all 7 scenarios, Private CI Deploy, optional Bastion toggle, playback controls, keyboard node inspection, and reduced motion', async ({
  page,
}) => {
  const monitor = await attachStrictCspAndMonitors(page)
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await openWorkspace(page, { config: autoConfig })
  await page.goto('/#architecture')

  // Reduced motion starts paused while still allowing manual Step / Play
  const playToggle = page.getByRole('button', { name: 'Play', exact: true })
  await expect(playToggle).toBeVisible()
  await expect(playToggle).toHaveAttribute('aria-pressed', 'false')

  // Default mode is Streamlined
  const modeTabs = page.getByRole('tablist', { name: 'Routing architecture' })
  await expect(
    modeTabs.getByRole('tab', { name: /Streamlined/ }),
  ).toHaveAttribute('aria-selected', 'true')
  const scenarioNav = page.getByRole('navigation', {
    name: 'Infrastructure traffic scenarios',
  })
  await expect(scenarioNav.getByRole('button')).toHaveCount(7)
  await expect(scenarioNav.getByRole('button').nth(2)).toContainText(
    'App Router → Direct',
  )
  await expect(scenarioNav.getByRole('button').nth(6)).toContainText(
    '6. Private CI Deploy',
  )

  // Step through all 7 scenarios in Streamlined mode
  for (let i = 0; i < 7; i += 1) {
    const btn = scenarioNav.getByRole('button').nth(i)
    await btn.click()
    await expect(btn).toHaveAttribute('aria-pressed', 'true')
  }

  // Verify Scenario 6 (Private CI Deploy) + optional Bastion Off -> On -> Off toggle
  const stepBtn = page.getByRole('button', { name: 'Step', exact: true })
  await stepBtn.click() // step 2/4
  await stepBtn.click() // step 3/4
  await stepBtn.click() // step 4/4 (NO BASTION default)
  await expect(page.locator('.arch-hop-badge')).toContainText('NO BASTION')

  const bastionToggle = page.getByRole('button', { name: /Bastion:/ })
  await expect(bastionToggle).toHaveText('Bastion: Off')
  await expect(bastionToggle).toHaveAttribute('aria-pressed', 'false')
  await expect(page.locator('[data-node="bastion"]')).toHaveClass(
    /is-optional-off/,
  )
  await expect(
    page.locator('[data-edge-active="e-bastion-jump"]'),
  ).toHaveAttribute('opacity', '0')

  await bastionToggle.click()
  await expect(bastionToggle).toHaveText('Bastion: On')
  await expect(bastionToggle).toHaveAttribute('aria-pressed', 'true')
  await expect(page.locator('.arch-inspector-name')).toHaveText('Azure Bastion')
  await expect(page.locator('.arch-hop-badge')).toContainText('BASTION ON')
  await expect(page.locator('[data-node="bastion"]')).toHaveClass(
    /is-optional-on/,
  )
  await expect(
    page.locator('[data-edge-active="e-bastion-jump"]'),
  ).toHaveAttribute('opacity', '0.95')

  await bastionToggle.click()
  await expect(bastionToggle).toHaveText('Bastion: Off')
  await expect(page.locator('.arch-hop-badge')).toContainText('NO BASTION')

  // Inspect Private CI Runner node in the peered Management VNet
  await page.locator('[data-node="runner"]').click()
  await expect(page.locator('.arch-inspector-name')).toHaveText(
    'Private CI Runner',
  )
  await expect(page.locator('.arch-spec-grid')).toContainText('Bastion-free')

  // Switch to Coordinator mode
  await modeTabs.getByRole('tab', { name: /Coordinator/ }).click()
  await expect(
    modeTabs.getByRole('tab', { name: /Coordinator/ }),
  ).toHaveAttribute('aria-selected', 'true')
  await expect(scenarioNav.getByRole('button').nth(2)).toContainText(
    'Chat → Coordinator → Specialists',
  )
  await expect(page.locator('.arch-inspector-name')).toContainText(
    'Private CI Runner',
  )

  // Switch back to Streamlined, test Step, active PE row highlight, Speed, Burst, and Play/Pause
  await modeTabs.getByRole('tab', { name: /Streamlined/ }).click()
  await scenarioNav.getByRole('button').nth(0).click()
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
  await expect(page.locator('.arch-wire-item').first()).toBeVisible()

  await playToggle.click()
  const pauseToggle = page.getByRole('button', { name: 'Pause', exact: true })
  await expect(pauseToggle).toHaveAttribute('aria-pressed', 'true')
  await pauseToggle.click()
  await expect(playToggle).toHaveAttribute('aria-pressed', 'false')

  // Inspect node by click
  await page.locator('[data-node="router"]').click()
  await expect(page.locator('.arch-inspector-name')).toHaveText(
    'Foundry Models (Work)',
  )
  await expect(page.locator('.arch-spec-grid')).toContainText(
    'terraform/model-router.tf',
  )

  // Inspect node by keyboard (focus + Enter)
  const frontDoorNode = page.locator('[data-node="frontdoor"]')
  await frontDoorNode.focus()
  await page.keyboard.press('Enter')
  await expect(page.locator('.arch-inspector-name')).toHaveText(
    'Azure Front Door',
  )
  await expect(page.locator('.arch-spec-grid')).toContainText(
    'Premium_AzureFrontDoor',
  )

  // Inspect node by keyboard (Space)
  const peNode = page.locator('[data-node="pebus"]')
  await peNode.focus()
  await page.keyboard.press('Space')
  await expect(page.locator('.arch-inspector-name')).toHaveText(
    'Private Endpoints',
  )
  await expect(page.locator('.arch-spec-grid')).toContainText(
    'terraform/network.tf',
  )

  // Verify portrait responsive layout (narrow viewport < 720px) has 19 nodes and zero overlaps
  await page.setViewportSize({ width: 412, height: 900 })
  await expect(page.locator('.arch-explorer')).toHaveAttribute(
    'data-orientation',
    'portrait',
  )
  const portraitCheck = await page.evaluate(() => {
    const doc = document.documentElement
    const nodeBoxes = Array.from(
      document.querySelectorAll('.arch-flow-svg .arch-node-g'),
    ).map((el) => {
      const r = el.getBoundingClientRect()
      return {
        left: r.left,
        right: r.right,
        top: r.top,
        bottom: r.bottom,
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
    return {
      horizontalOverflow: doc.scrollWidth > doc.clientWidth + 1,
      nodeCount: nodeBoxes.length,
      overlaps,
    }
  })
  expect(portraitCheck.horizontalOverflow).toBe(false)
  expect(portraitCheck.nodeCount).toBe(19)
  expect(portraitCheck.overlaps).toBe(0)

  await monitor.expectClean()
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

  // Capture Scenario 0 ("All Traffic", step "1. TRIAGE (~100t)") with Foundry
  // Models (Work) selected so every node in the private backbone renders at
  // full contrast while the streamlined routing conduits and live wire stream
  // showcase both ingress and triage hops cleanly.
  await page
    .getByRole('navigation', { name: 'Infrastructure traffic scenarios' })
    .getByRole('button')
    .nth(0)
    .click()
  await page.getByRole('button', { name: 'Step', exact: true }).click()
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

  // Navigate to Troubleshoot via Developer tools sidebar
  await workspaceNav(page)
    .getByRole('button', { name: 'Troubleshoot', exact: true })
    .click()
  await expect(page).toHaveURL(/#architecture$/)
  await expect.poll(() => state.healthRequests).toBe(1)
  expect(state.healthUrls[0]).not.toContain('refresh=1')

  // Scenario walkthrough stream panel uses honest illustrative labeling
  await expect(
    page.getByRole('heading', { name: 'Simulated Flow Steps', exact: true }),
  ).toBeVisible()
  await expect(page.locator('.arch-orient-tag')).toContainText(['Illustrative'])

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

  // Exit trace returns to scenario mode; Run live check hits ?refresh=1 and recovers Foundry
  await page.getByRole('button', { name: 'Exit trace', exact: true }).click()
  await expect(page.locator('.arch-hud')).not.toHaveClass(/is-live-trace/)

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

  await workspaceNav(page)
    .getByRole('button', { name: 'Troubleshoot', exact: true })
    .click()
  const liveBar = page.locator('.arch-live-bar')
  await expect(liveBar).toHaveAttribute('data-health', 'warning')
  await expect(liveBar).toContainText('Live probes healthy · 1 issue in tab')
  await expect(
    liveBar.getByRole('button', { name: /Foundry & Models/ }),
  ).toHaveAttribute('data-health', 'healthy')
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

  await workspaceNav(page)
    .getByRole('button', { name: 'Troubleshoot', exact: true })
    .click()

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

  // Slow turn appears as SLOW issue and displays per-stage timing breakdown in Component Inspector
  const traceItem = page.locator('.arch-trace-list .arch-trace-item').first()
  await expect(traceItem).toContainText('SLOW')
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
  await workspaceNav(page)
    .getByRole('button', { name: 'Troubleshoot', exact: true })
    .click()
  await expect(
    page.getByRole('link', { name: /Open Observatory/ }),
  ).toHaveCount(0)
})
