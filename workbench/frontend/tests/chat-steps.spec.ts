import { expect, test } from '@playwright/test'
import { agent, openSteps, openWorkspace, send } from './helpers/chat-lab'
import { hoodSwitch } from './helpers/navigation'

test('How I got this lists the recorded steps in plain words', async ({
  page,
}, testInfo) => {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await openWorkspace(page, {
    receipts: [
      {
        tool: 'review_contract',
        call_id: 'call-1',
        verified: true,
        agent: 'finance-contract-control-agent',
        output: 'Synthetic specialist output.',
      },
    ],
  })
  await send(page)
  const panel = page.locator('.answer-details')
  await expect(panel).not.toHaveAttribute('open')
  await expect(panel.locator(':scope > summary')).toHaveText(
    /Worked for \d+\.\ds · Asked another agent/,
  )
  await expect(page.locator('.assistant-heading .asked-chip')).toHaveText(
    'Asked Finance contract control agent',
  )
  // One closed disclosure holds the steps and execution details.
  await expect(page.locator('.answer-steps')).toBeHidden()
  await expect(page.locator('.receipt-details')).toBeHidden()
  const steps = await openSteps(page)
  await expect(steps.locator('.answer-step-text')).toHaveText([
    /^Asked Finance contract control agent/,
    /^Wrote the reply/,
  ])
  await expect(steps.locator('.answer-step-state')).toHaveText(['Confirmed'])
  await expect(page.locator('.review-note')).toHaveCount(0)
  await expect(
    page.getByRole('button', { name: 'Continue in a new chat' }),
  ).toBeVisible()
  await expect(page.locator('.receipt-details')).not.toHaveAttribute('open')
  expect(
    await panel.evaluate(
      (element) =>
        element.getBoundingClientRect().right <= innerWidth &&
        document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true)
  await panel.screenshot({ path: testInfo.outputPath('answer-steps.png') })
  await page.emulateMedia({ colorScheme: 'dark' })
  await expect(steps.getByText('Confirmed', { exact: true })).toBeVisible()
  await panel.screenshot({ path: testInfo.outputPath('answer-steps-dark.png') })
})

test('How I got this keeps tool names and timing under the hood', async ({
  page,
}) => {
  await openWorkspace(page)
  await send(page)
  const steps = await openSteps(page)
  // Tests run with Under the hood on.
  await expect(steps.locator('.answer-step').first()).toContainText(
    'lookup_support_account \u2192 customer-support-escalation-agent',
  )
  await expect(steps.locator('.answer-step').last()).toContainText(/s total/)
  await hoodSwitch(page).uncheck()
  await expect(steps.getByText('lookup_support_account')).toBeHidden()
  await expect(steps.getByText(/s total/)).toBeHidden()
})

test('How I got this marks unconfirmed steps', async ({ page }) => {
  await openWorkspace(page, {
    receipts: [
      {
        tool: 'lookup_support_account',
        call_id: null,
        verified: false,
        agent: null,
        output: null,
      },
    ],
  })
  await send(page)
  const steps = await openSteps(page)
  await expect(steps.locator('.answer-step').first()).toHaveClass(/unverified/)
  await expect(steps.locator('.answer-step-text').first()).toHaveText(
    /^Checked support account/,
  )
  await expect(steps.locator('.answer-step-state')).toHaveText([
    'Not confirmed',
  ])
  await expect(steps.getByText('Confirmed', { exact: true })).toHaveCount(0)
})

test('self-targeted lookups on a created agent read as lookups, not a handoff', async ({
  page,
}) => {
  const created = {
    ...agent,
    id: 'created-support-triage',
    label: 'Support escalation triage',
    agent: 'support-escalation-triage-1a2b',
    tools: { lookup_support_account: 'support-escalation-triage-1a2b' },
  }
  await openWorkspace(page, {
    config: { agents: [created], default_agent: created.id },
    receipts: [
      {
        tool: 'lookup_support_account',
        call_id: 'call-1',
        verified: true,
        agent: created.agent,
        output: 'Synthetic account record.',
      },
    ],
  })
  await send(page)
  await expect(page.locator('.answer-details > summary')).toHaveText(
    /Worked for \d+\.\ds · Used 1 lookup/,
  )
  const steps = await openSteps(page)
  await expect(steps.locator('.answer-step-text').first()).toHaveText(
    /^Checked support account/,
  )
  await expect(steps).not.toContainText('Asked')
})

test('answers without receipts say no steps were recorded', async ({
  page,
}) => {
  await openWorkspace(page, { receipts: [] })
  await send(page)
  await expect(page.locator('.assistant-message')).toContainText(
    'Section 1 is missing a budget.',
  )
  await expect(page.locator('.answer-details > summary')).toHaveText(
    /Worked for \d+\.\ds · Answered directly/,
  )
  const steps = await openSteps(page)
  await expect(page.locator('.answer-steps-note')).toContainText(
    'Answered directly with no extra lookups.',
  )
  await expect(steps.locator('.answer-step-text')).toHaveText([
    /^Wrote the reply/,
  ])
  await expect(page.locator('.receipt-details > summary')).toContainText(
    'Execution details',
  )
})

test('expanded Worked for drawer shows compact per-stage timings while keeping the folded summary clean', async ({
  page,
}) => {
  await openWorkspace(page, {
    receipts: [],
    elapsedMs: 9400,
    timings: {
      total_ms: 9400,
      triage_ms: 300,
      specialist_ms: 9100,
    },
  })
  await send(page)
  const summary = page.locator('.answer-details > summary')
  await expect(summary).toHaveText('Worked for 9.4s · Answered directly', {
    useInnerText: true,
  })
  await expect(page.locator('.answer-timings')).toBeHidden()
  const steps = await openSteps(page)
  await expect(steps.locator('li')).toHaveCount(1)
  await expect(
    page.locator('.answer-details').last().locator('.answer-timings'),
  ).toHaveText('Triage 0.3s · Specialist 9.1s')
})
