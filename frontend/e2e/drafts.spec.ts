import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { type Page, expect, test } from '@playwright/test'
import { E2E } from '../playwright.config'

type Fixture = { repo_id: string }
const fixture = () => JSON.parse(readFileSync(join(E2E, 'fixture.json'), 'utf-8')) as Fixture

/** Opens `prompts/route.txt` ("Pick a route.") in the draft editor from its content view. */
async function editRoute(page: Page) {
  const { repo_id } = fixture()
  await page.goto(`/#/repos/${repo_id}`)
  const prompts = page.getByRole('navigation', { name: 'Prompts' })
  await prompts.getByText('route.txt').click()
  await expect(page.getByRole('region', { name: 'Version', exact: true })).toContainText('Pick a route.')
  await page.getByRole('link', { name: 'Edit', exact: true }).click()
  const editor = page.getByRole('textbox', { name: 'Draft text' })
  await expect(editor).toHaveValue('Pick a route.\n')
  return editor
}

/** The stored draft keys of this origin (design §21.2: drafts live only in this browser). */
function draftKeys(page: Page): Promise<string[]> {
  return page.evaluate(() => Object.keys(localStorage).filter((k) => k.startsWith('lite-prompt:draft:')))
}

test('P9a: edit a prompt, compare the draft with its base, download its patch', async ({ page }) => {
  const editor = await editRoute(page)
  await editor.fill('Pick a path.\n')
  await page.getByRole('link', { name: 'Compare with base' }).click()

  await expect(page).toHaveURL(/compare\?.*right_rev=DRAFT/)
  await expect(page.getByText('Draft — only in this browser, not in git')).toBeVisible()
  await expect(page.locator('ins', { hasText: 'path' }).first()).toBeVisible()
  await expect(page.getByLabel('Diff summary')).toContainText('v1 ')
  await expect(page.getByLabel('Diff summary')).toContainText('→ Draft')

  await page.getByRole('link', { name: 'Edit draft' }).click()
  await expect(editor).toHaveValue('Pick a path.\n')
  const [download] = await Promise.all([
    page.waitForEvent('download'),
    page.getByRole('button', { name: 'Download patch' }).click(),
  ])
  expect(download.suggestedFilename()).toBe('route.txt.patch')
  const stream = await download.createReadStream()
  const chunks: Buffer[] = []
  for await (const chunk of stream) chunks.push(chunk as Buffer)
  const patch = Buffer.concat(chunks).toString('utf-8')
  expect(patch).toContain('-Pick a route.')
  expect(patch).toContain('+Pick a path.')
})

test('P9a: Discard asks in the app’s dialog; Escape keeps the draft, Discard removes it', async ({ page }) => {
  const editor = await editRoute(page)
  await editor.fill('Pick a path.\n')
  await expect.poll(() => draftKeys(page)).toHaveLength(1)

  await page.getByRole('button', { name: 'Discard' }).click()
  const dialog = page.getByRole('dialog', { name: 'Discard this draft?' })
  await expect(dialog).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(dialog).toBeHidden()
  await expect(editor).toHaveValue('Pick a path.\n')
  expect(await draftKeys(page)).toHaveLength(1)

  await page.getByRole('button', { name: 'Discard' }).click()
  await expect(dialog).toBeVisible()
  await dialog.getByRole('button', { name: 'Discard' }).click()
  await expect(page).toHaveURL(/#\/repos\/[0-9a-f]+\?at=[0-9a-f]{40}&path=prompts%2Froute\.txt$/)
  expect(await draftKeys(page)).toEqual([])
  await expect(page.getByRole('button', { name: 'Left side: Draft' })).toHaveCount(0)
})
