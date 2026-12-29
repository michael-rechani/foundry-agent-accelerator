import { expect, test } from '@playwright/test'
import { docsScreenshot } from './fixtures'
import { openDetails, openWorkspace, send } from './helpers/chat-lab'
import { support } from './helpers/catalog'
import { openLibrary, openPreviewInChat } from './helpers/library-lab'
import { openBuild, openChat, openPerformance } from './helpers/navigation'

test.use({ storageState: { cookies: [], origins: [] } })

const usage = {
  input_tokens: 100,
  output_tokens: 20,
  total_tokens: 120,
  cached_tokens: 0,
  reasoning_tokens: null,
}
const observed = {
  deployment: 'model-router',
  calls: [
    { reported_model: 'gpt-4.1', model_status: 'reported', usage },
    {
      reported_model: 'gpt-4.1-mini',
      model_status: 'reported',
      usage: {
        ...usage,
        input_tokens: 150,
        output_tokens: 40,
        total_tokens: 190,
      },
    },
    { reported_model: null, model_status: 'not_reported', usage: null },
    { reported_model: null, model_status: 'invalid', usage: null },
  ],
}

test('direct preview reports each model call without inferring routing', async ({
  page,
}, testInfo) => {
  const state = await openLibrary(page, {
    libraryPreview: true,
    chatObservation: observed,
    chatUsage: null,
  })
  await page.getByRole('switch', { name: /Developer tools/ }).check()
  await openPreviewInChat(page, support.label)
  await page.getByRole('button', { name: 'Send message' }).click()
  await expect(page.locator('.assistant-message')).toHaveCount(1)
  expect(state.chat[0].agent_id).toBe(`library-${support.id}`)
  const details = await openDetails(page)
  await details.locator('.receipt-details > summary').click()
  const model = details.getByRole('region', { name: 'Model calls' })
  await expect(details.locator('.usage-detail')).toContainText(
    'Complete token totals were not reported for this answer.',
  )
  await expect(details.locator('.usage-detail')).toContainText(
    'a count missing from any call is not totaled',
  )
  await expect(model).toContainText('Requested deployment: model-router')
  const calls = model
    .getByRole('list', { name: 'Reported model calls' })
    .getByRole('listitem')
  await expect(calls).toHaveCount(4)
  await expect(calls.nth(0)).toContainText('Reported model: gpt-4.1')
  await expect(calls.nth(0)).toContainText('Tokens: 100 input')
  await expect(calls.nth(0)).toContainText('0 cached input')
  await expect(calls.nth(0)).toContainText('reasoning not reported')
  await expect(calls.nth(1)).toContainText('Reported model: gpt-4.1-mini')
  await expect(calls.nth(2)).toContainText(
    'Underlying model not reported by service.',
  )
  await expect(calls.nth(2)).toContainText('Token usage not reported.')
  await expect(calls.nth(3)).toContainText(
    'Reported model name could not be read.',
  )
  await expect(model).toContainText(
    'does not by itself prove which model served',
  )
  await expect(model).toContainText(
    'Model names and token counts were reported by the service.',
  )
  await expect(page.locator('.assistant-heading')).toContainText(
    'Token total not reported',
  )
  await page.locator('.agent-about > summary').click()
  await expect(
    page.getByRole('complementary', { name: 'Selected agent guide' }),
  ).toContainText('Complete totals not reported')
  await page.locator('.agent-about > summary').click()
  await model.scrollIntoViewIfNeeded()
  await page.screenshot({
    path: testInfo.outputPath('model-observation-desktop.png'),
    animations: 'disabled',
  })
  await page.getByRole('switch', { name: /Developer tools/ }).uncheck()
  await expect(model).toBeHidden()
})

test('designer details survive saving and are labeled unverified when reopened', async ({
  page,
}) => {
  const singleCall = { ...observed, calls: [observed.calls[0]] }
  const state = await openWorkspace(page, {
    config: {
      library_preview: {
        enabled: true,
        reason: null,
        agent: 'lab-library-preview',
      },
    },
    startup: true,
    receipts: [],
    modelObservation: singleCall,
  })
  await openBuild(page)
  await send(page, 'Help me design an agent')
  expect(state.requests[0].agent_id).toBe('library-agent-designer')
  const modelDetails = page.locator('.receipt-details')
  await expect(modelDetails).toBeHidden()
  await page.getByRole('switch', { name: /Developer tools/ }).check()
  await modelDetails.locator('summary').click()
  await expect(modelDetails).toContainText('Requested deployment: model-router')
  await expect(modelDetails).not.toContainText('not reverified')
  await page.getByRole('button', { name: 'Save to shared history' }).click()
  await expect.poll(() => state.saves.length).toBe(1)
  expect(state.saves[0].turns[0].result.model_observation).toEqual(singleCall)
  await page.reload()
  await page.getByRole('button', { name: /^Shared history/ }).click()
  await page.locator('.saved-open').click()
  const savedDetails = page.locator('.receipt-details')
  await savedDetails.locator('summary').click()
  await expect(savedDetails).toContainText(
    'Saved values are not reverified after reopening.',
  )
  await expect(savedDetails).toContainText('Reported model: gpt-4.1')
  expect(state.requests).toHaveLength(1)
})

test('hosted answers record valid model observations in details, history, and Performance', async ({
  page,
}) => {
  const hostedObserved = {
    deployment: 'gpt-5.4-mini',
    calls: [
      {
        reported_model: 'gpt-5.4-mini',
        model_status: 'reported' as const,
        usage,
      },
    ],
  }
  const state = await openWorkspace(page, {
    startup: true,
    usage,
    modelObservation: hostedObserved,
  })
  await page.getByRole('switch', { name: /Developer tools/ }).check()
  await send(page)
  const details = await openDetails(page)
  await details.locator('.receipt-details > summary').click()
  const model = details.getByRole('region', { name: 'Model calls' })
  await expect(model).toContainText('Requested deployment: gpt-5.4-mini')
  await expect(model).toContainText('Reported model: gpt-5.4-mini')

  await page.getByRole('button', { name: 'Save to shared history' }).click()
  await expect.poll(() => state.saves.length).toBe(1)
  expect(state.saves[0].turns[0].result.model_observation).toEqual(
    hostedObserved,
  )

  await openPerformance(page)
  const breakdown = page.getByRole('table', { name: 'Models & routing' })
  await expect(breakdown.locator('tbody tr')).toHaveCount(1)
  await expect(breakdown.locator('tbody tr').first()).toContainText(
    'gpt-5.4-mini',
  )
  await expect(
    page.getByRole('table', { name: 'Recent requests' }).locator('tbody tr'),
  ).toContainText('gpt-5.4-mini')
})

test('malformed model observations are rejected without breaking chat or saving', async ({
  page,
}) => {
  const state = await openWorkspace(page, {
    startup: true,
    modelObservation: { bad: true } as unknown as typeof observed,
  })
  await page.getByRole('switch', { name: /Developer tools/ }).check()
  await send(page)
  await expect(page.locator('.model-route-badge')).toHaveCount(0)
  const details = await openDetails(page)
  await details.locator('.receipt-details > summary').click()
  await expect(details).toContainText('Model details could not be read.')
  await expect(details).not.toContainText('gpt-4.1')
  await page.getByRole('button', { name: 'Save to shared history' }).click()
  await expect.poll(() => state.saves.length).toBe(1)
  expect(state.saves[0].turns[0].result.model_observation).toBeNull()
})

test('benchmark model selector stays hidden when fewer than two models are advertised', async ({
  page,
}) => {
  const state = await openLibrary(page, {
    libraryPreview: {
      default_model: 'model-router',
      benchmark_models: ['model-router'],
    },
    chatObservation: {
      deployment: 'model-router',
      calls: [
        { reported_model: 'gpt-6-luna', model_status: 'reported', usage },
      ],
    },
    chatUsage: usage,
  })
  await openPreviewInChat(page, support.label)
  await expect(page.getByRole('combobox', { name: 'Model' })).toHaveCount(0)
  await page.getByRole('button', { name: 'Send message' }).click()
  await expect(page.locator('.assistant-message')).toHaveCount(1)
  expect('model' in state.chat[0]).toBe(false)
})

test('benchmark model selector switches models and Performance breaks down routing side-by-side', async ({
  page,
}, testInfo) => {
  const turnUsages = [
    {
      input_tokens: 400,
      output_tokens: 100,
      total_tokens: 500,
      cached_tokens: 0,
      reasoning_tokens: 0,
    },
    {
      input_tokens: 600,
      output_tokens: 200,
      total_tokens: 800,
      cached_tokens: 0,
      reasoning_tokens: 0,
    },
    {
      input_tokens: 500,
      output_tokens: 150,
      total_tokens: 650,
      cached_tokens: 0,
      reasoning_tokens: 0,
    },
  ]
  const state = await openLibrary(page, {
    libraryPreview: {
      default_model: 'model-router',
      benchmark_models: ['model-router', 'gpt-4.1'],
    },
    chatUsage: (_body, index) => turnUsages[index] ?? usage,
    chatObservation: (body, index) => {
      if (body.model === 'gpt-4.1') {
        return {
          deployment: 'gpt-4.1',
          calls: [
            {
              reported_model: 'gpt-4.1',
              model_status: 'reported',
              usage: turnUsages[2],
            },
          ],
        }
      }
      if (index === 1) {
        return {
          deployment: 'model-router',
          calls: [
            {
              reported_model: 'gpt-6-luna',
              model_status: 'reported',
              usage: turnUsages[0],
            },
            {
              reported_model: 'DeepSeek-V4.1-Flash',
              model_status: 'reported',
              usage: turnUsages[1],
            },
          ],
        }
      }
      return {
        deployment: 'model-router',
        calls: [
          {
            reported_model: 'gpt-6-luna',
            model_status: 'reported',
            usage: turnUsages[0],
          },
        ],
      }
    },
  })

  await page.getByRole('switch', { name: /Developer tools/ }).check()
  await openPreviewInChat(page, support.label)

  const selector = page.getByRole('combobox', { name: 'Model' })
  await expect(selector).toBeVisible()
  await expect(selector).toHaveValue('model-router')
  await expect(selector.locator('option')).toHaveText([
    'model-router (default)',
    'gpt-4.1',
  ])

  // Turn 1: default model omits `model` in the request body.
  await page.getByRole('button', { name: 'Send message' }).click()
  await expect(page.locator('.assistant-message')).toHaveCount(1)
  expect('model' in state.chat[0]).toBe(false)

  // Turn 2: multi-hop routed turn on default deployment.
  await page
    .getByRole('textbox', { name: 'Message' })
    .fill('Check follow-up details')
  await page.getByRole('button', { name: 'Send message' }).click()
  await expect(page.locator('.assistant-message')).toHaveCount(2)
  expect('model' in state.chat[1]).toBe(false)

  // Turn 3: switch to alternate allowlisted benchmark model.
  await selector.selectOption('gpt-4.1')
  const strip = page.getByRole('group', { name: 'Chat agent' })
  await expect(strip.getByText('gpt-4.1', { exact: true })).toBeVisible()
  await expect(
    strip.getByRole('button', { name: /Model routing:/ }),
  ).toHaveCount(0)
  await page
    .getByRole('textbox', { name: 'Message' })
    .fill('Re-run on fixed model')
  await page.getByRole('button', { name: 'Send message' }).click()
  await expect(page.locator('.assistant-message')).toHaveCount(3)
  expect(state.chat[2].model).toBe('gpt-4.1')

  // Switching to a hosted/ready agent hides the benchmark selector and omits `model`.
  await openPerformance(page)

  const breakdown = page.getByRole('table', { name: 'Models & routing' })
  await expect(breakdown).toBeVisible()
  const rows = breakdown.locator('tbody tr')
  await expect(rows).toHaveCount(3)
  await expect(rows.nth(0)).toContainText('gpt-4.1')
  await expect(rows.nth(0)).toContainText('1 (33%)')
  await expect(rows.nth(0)).toContainText('500 / 150 / 650')
  await expect(rows.nth(1)).toContainText('model-router')
  await expect(rows.nth(1)).toContainText('gpt-6-luna')
  await expect(rows.nth(1)).toContainText('400 / 100 / 500')
  await expect(rows.nth(2)).toContainText('model-router')
  await expect(rows.nth(2)).toContainText('gpt-6-luna, DeepSeek-V4.1-Flash')
  await expect(rows.nth(2)).toContainText('600 / 200 / 800')

  const recent = page.getByRole('table', { name: 'Recent requests' })
  const recentRows = recent.locator('tbody tr')
  await expect(recentRows).toHaveCount(3)
  await expect(recentRows.nth(0)).toContainText('gpt-4.1')
  await expect(recentRows.nth(1)).toContainText(
    'model-router → gpt-6-luna, DeepSeek-V4.1-Flash',
  )
  await expect(recentRows.nth(2)).toContainText('model-router → gpt-6-luna')

  await breakdown.scrollIntoViewIfNeeded()
  await page.screenshot({
    path: testInfo.outputPath('performance-models-routing.png'),
    animations: 'disabled',
  })
})

test('hosted chat hides benchmark selector even when preview benchmark_models exist', async ({
  page,
}) => {
  const state = await openWorkspace(page, {
    startup: true,
    config: {
      library_preview: {
        enabled: true,
        reason: null,
        agent: 'lab-library-preview',
        default_model: 'model-router',
        benchmark_models: ['model-router', 'gpt-4.1'],
      },
    },
  })
  // Agent designer is a direct preview, so the selector appears and allows choosing an alternate model.
  await openBuild(page)
  const selector = page.getByRole('combobox', { name: 'Model' })
  await expect(selector).toBeVisible()
  await selector.selectOption('gpt-4.1')

  // Switching to a hosted agent hides the selector and must not leak `model`.
  await openChat(page)
  await expect(page.getByRole('combobox', { name: 'Model' })).toHaveCount(0)

  await send(page, 'Review synthetic APP-1')
  expect('model' in state.requests[0]).toBe(false)

  await page.getByRole('switch', { name: /Developer tools/ }).check()
  await openPerformance(page)
  await expect(
    page.getByRole('region', { name: 'Models & routing' }),
  ).toContainText(
    'Completed requests so far didn’t report a deployment or underlying model.',
  )
  await expect(
    page.getByRole('table', { name: 'Recent requests' }).locator('tbody tr'),
  ).toContainText('—')
})

test('Performance reference prices estimate routed GA models, flag unpriced preview models, and fill manual rates', async ({
  page,
}) => {
  await openLibrary(page, {
    libraryPreview: {
      default_model: 'model-router',
      benchmark_models: ['model-router', 'gpt-4.1'],
    },
    chatUsage: {
      input_tokens: 1_000_000,
      output_tokens: 100_000,
      total_tokens: 1_100_000,
      cached_tokens: 0,
      reasoning_tokens: 0,
    },
    chatObservation: {
      deployment: 'model-router',
      calls: [
        {
          reported_model: 'gpt-6-luna',
          model_status: 'reported',
          usage: {
            input_tokens: 1_000_000,
            output_tokens: 100_000,
            total_tokens: 1_100_000,
            cached_tokens: 0,
            reasoning_tokens: 0,
          },
        },
        {
          reported_model: 'gpt-6.1-sol-2026-09-29',
          model_status: 'reported',
          usage: {
            input_tokens: 1_000_000,
            output_tokens: 100_000,
            total_tokens: 1_100_000,
            cached_tokens: 500_000,
            reasoning_tokens: 0,
          },
        },
        {
          reported_model: 'DeepSeek-V4.1-Flash',
          model_status: 'reported',
          usage: {
            input_tokens: 500,
            output_tokens: 100,
            total_tokens: 600,
            cached_tokens: 0,
            reasoning_tokens: 0,
          },
        },
      ],
    },
  })

  await page.getByRole('switch', { name: /Developer tools/ }).check()
  await openPreviewInChat(page, support.label)
  await page.getByRole('button', { name: 'Send message' }).click()
  await expect(page.locator('.assistant-message')).toHaveCount(1)

  await openPerformance(page)

  const cost = page.getByRole('region', { name: 'Token usage and cost' })
  // Manual rates remain empty until the user explicitly applies them.
  await expect(cost.locator('.metric-strip')).toContainText(
    /Estimated cost\s*Add your rates/,
  )

  await cost.locator('.reference-prices > summary').click()
  const refTable = cost.getByRole('table', {
    name: 'Per-model reference estimate',
  })
  await expect(refTable).toBeVisible()
  await expect(refTable).toContainText('gpt-6-luna')
  await expect(refTable).toContainText('gpt-6.1-sol')
  await expect(cost.locator('.reference-prices')).toContainText('$2.48')
  await expect(cost.locator('.reference-prices')).toContainText(
    'Model Router fee at $0.14/1M input tokens',
  )
  await expect(cost.locator('.reference-prices')).toContainText(
    'Unpriced model(s) not in the 2026-12-08 GA snapshot: DeepSeek-V4.1-Flash',
  )
  await expect(cost.locator('.reference-prices')).toContainText(
    'gpt-realtime-2.1-mini',
  )

  await cost.getByLabel('Reference model preset').selectOption('gpt-6.1-sol')
  await cost.getByRole('button', { name: 'Fill rates' }).click()
  await expect(
    cost.getByLabel('Input rate per 1M tokens', { exact: true }),
  ).toHaveValue('2')
  await expect(cost.getByLabel('Output rate per 1M tokens')).toHaveValue('10')
  await expect(cost.getByLabel('Cached input rate per 1M tokens')).toHaveValue(
    '0.1',
  )
  await cost.getByRole('button', { name: 'Use rates' }).click()
  await expect(cost.locator('.metric-strip')).toContainText(
    /Estimated cost\s*3$/,
  )
})

test('shows a default-visible model routing badge with Developer tools off and stays truthful when unreported', async ({
  page,
}, testInfo) => {
  const observations = [
    {
      deployment: 'model-router',
      calls: [
        { reported_model: 'gpt-5-mini', model_status: 'reported', usage },
      ],
    },
    { ...observed, calls: observed.calls.slice(0, 2) },
    {
      deployment: 'model-router',
      calls: [
        { reported_model: null, model_status: 'not_reported', usage: null },
      ],
    },
    {
      deployment: 'model-router',
      calls: [
        { reported_model: 'model-router', model_status: 'reported', usage },
      ],
    },
  ]

  await openLibrary(page, {
    libraryPreview: { default_model: 'model-router' },
    chatAnswer:
      '**Bottom line — Ticket #8841 (Northwind Logistics, ACCT-NW-401):** Hold any credit commitment until engineering confirms severity and resolves the 90-minute start-time conflict.\n\n' +
      '- **Time open (09:30 UTC):** Customer email `02:00 UTC → 7h 30m` vs. alert `03:30 UTC → 6h 00m`.\n' +
      '- **Approval required:** Support Lead + VP Customer Success ($750 credit exceeds frontline tier; renewal risk flagged).\n\n' +
      '**UNSENT DRAFT — Human confirmation required**\n' +
      'Hi Priya, we have escalated ticket #8841 for EXP-902 to on-call engineering and will share a verified update once log review completes.',
    chatObservation: (_body, index) => observations[index] ?? null,
    chatUsage: usage,
  })
  await expect(
    page.getByRole('switch', { name: /Developer tools/ }),
  ).not.toBeChecked()

  await openPreviewInChat(page, support.label)

  const modelRouting = page.getByRole('button', { name: /Model routing:/ })
  const routingPanel = page.getByRole('region', { name: 'Model routing' })
  await expect(modelRouting).toHaveAccessibleName(/See which model answers/)
  await modelRouting.focus()
  await page.keyboard.press('Enter')
  await expect(routingPanel).toContainText(
    'The router picks a model per request.',
  )
  await expect(routingPanel).toContainText('After a reply')
  const triggerBounds = await modelRouting.boundingBox()
  const panelBounds = await routingPanel.boundingBox()
  expect(panelBounds?.x).toBeCloseTo(triggerBounds!.x, 0)
  expect(panelBounds?.y).toBeGreaterThan(
    triggerBounds!.y + triggerBounds!.height,
  )
  await page.keyboard.press('Tab')
  await expect(
    routingPanel.getByRole('button', { name: 'Close model routing' }),
  ).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(routingPanel).toBeHidden()
  await expect(modelRouting).toBeFocused()

  await modelRouting.click()
  await docsScreenshot(page, testInfo, 'router-empty-light.png')
  await page.emulateMedia({ colorScheme: 'dark' })
  await docsScreenshot(page, testInfo, 'router-empty-dark.png')
  await page.emulateMedia({ colorScheme: 'light' })

  // Turn 1: single routed model shows `model-router → gpt-5-mini` while under-the-hood details stay hidden.
  await page.getByRole('button', { name: 'Send message' }).click()
  const turn1 = page.locator('.assistant-message').nth(0)
  await expect(turn1).toBeVisible()
  const badge1 = turn1.locator('.model-route-badge')
  await expect(badge1).toBeVisible()
  await expect(badge1).toHaveText('model-router → gpt-5-mini')
  await expect(badge1).toHaveClass(/is-routed/)
  await expect(turn1.locator('.receipt-details')).toBeHidden()
  await expect(modelRouting).toHaveAccessibleName(/gpt-5-mini \(last reply\)/)

  // Turn 2: multiple distinct models across calls summarizes concisely with `+ N more`.
  const editor = page.getByRole('textbox', { name: 'Message' })
  await editor.fill('Second check with multiple calls')
  await page.getByRole('button', { name: 'Send message' }).click()
  const badge2 = page
    .locator('.assistant-message')
    .nth(1)
    .locator('.model-route-badge')
  await expect(badge2).toBeVisible()
  await expect(badge2).toHaveText('model-router → gpt-4.1 + 1 more')
  await expect(badge2).toHaveClass(/is-routed/)
  await expect(modelRouting).toHaveAccessibleName(/gpt-4.1-mini \(last reply\)/)
  await modelRouting.click()
  await expect(routingPanel.getByRole('listitem')).toHaveText([
    'Reply 1: gpt-5-mini',
    /Reply 2: gpt-4.1-mini\s*Also used \(tool calls\): gpt-4.1/,
  ])
  await expect(routingPanel).not.toContainText(
    'Second check with multiple calls',
  )
  await docsScreenshot(page, testInfo, 'router-replies-light.png')
  await page.emulateMedia({ colorScheme: 'dark' })
  await docsScreenshot(page, testInfo, 'model-routing-dark.png')
  await page.emulateMedia({ colorScheme: 'light' })

  // Turn 3: unreported underlying model shows only `<deployment>` without an arrow.
  await editor.fill('Third check without reported model')
  await page.getByRole('button', { name: 'Send message' }).click()
  const badge3 = page
    .locator('.assistant-message')
    .nth(2)
    .locator('.model-route-badge')
  await expect(badge3).toBeVisible()
  await expect(badge3).toHaveText('model-router')
  await expect(badge3).not.toHaveClass(/is-routed/)
  await expect(modelRouting).toHaveAccessibleName(/not reported \(last reply\)/)
  await modelRouting.click()
  await expect(routingPanel.getByRole('listitem').last()).toHaveText(
    'Reply 3: not reported',
  )

  // Turn 4: service echoing deployment name omits the misleading arrow too.
  await editor.fill('Fourth check echoing deployment')
  await page.getByRole('button', { name: 'Send message' }).click()
  const badge4 = page
    .locator('.assistant-message')
    .nth(3)
    .locator('.model-route-badge')
  await expect(badge4).toBeVisible()
  await expect(badge4).toHaveText('model-router')
  await expect(badge4).not.toHaveClass(/is-routed/)
})
