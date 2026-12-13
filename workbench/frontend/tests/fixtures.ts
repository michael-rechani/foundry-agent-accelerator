import { readFile } from 'node:fs/promises'
import type { Page, TestInfo } from '@playwright/test'
import type { Agent } from '../src/workspace-config'

export const registry: Agent[] = JSON.parse(
  await readFile(new URL('../../agents.json', import.meta.url), 'utf8'),
)
export const guidedReview = registry.find(
  (item) => item.id === 'customer-support-escalation',
)!

export async function screenshot(
  page: Page,
  testInfo: TestInfo,
  filename: string,
) {
  await page.screenshot({
    path: testInfo.outputPath(filename),
    fullPage: true,
    animations: 'disabled',
  })
}

// README and docs pictures show the plain view a first-time visitor sees, in
// the Aurora look. Desktop specs start with Under the hood on, so switch it off
// for the picture and back on afterwards.
export async function docsScreenshot(
  page: Page,
  testInfo: TestInfo,
  filename: string,
) {
  const hood = page.getByRole('switch', { name: /Developer tools/ })
  const wasOn = await hood.isChecked()
  if (wasOn) await hood.uncheck()
  const look = await page.evaluate(() => {
    const root = document.documentElement
    const previous = root.dataset.look ?? ''
    root.dataset.look = 'aurora'
    return previous
  })
  await page.evaluate(
    () =>
      new Promise<void>((resolve) =>
        requestAnimationFrame(() => requestAnimationFrame(() => resolve())),
      ),
  )
  await page.evaluate(() => (document.activeElement as HTMLElement)?.blur())
  await page.mouse.move(0, 0)
  try {
    await screenshot(page, testInfo, filename)
  } finally {
    await page.evaluate((previous) => {
      document.documentElement.dataset.look = previous
    }, look)
    if (wasOn) await hood.check()
  }
}
