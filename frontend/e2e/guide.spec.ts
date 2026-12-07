import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { expect, test } from '@playwright/test'
import { E2E } from '../playwright.config'

type Fixture = { repo_id: string }

test('guide: "How to use" → step 4 "Show me" outlines the L and R buttons on the repo page', async ({ page }) => {
  const { repo_id } = JSON.parse(readFileSync(join(E2E, 'fixture.json'), 'utf-8')) as Fixture
  await page.goto('/')
  await page.getByRole('banner').getByRole('link', { name: 'How to use' }).click()
  await expect(page).toHaveURL(/#\/guide$/)
  await expect(page.getByRole('heading', { level: 2 })).toHaveCount(7)

  await page.getByRole('link', { name: 'Show me: the L and R buttons' }).click()
  // the fixture's code prompt with two versions, on the first listed repo
  await expect(page).toHaveURL(new RegExp(`#/repos/${repo_id}\\?.*hl=lr`))
  await expect(page).toHaveURL(/path=src%2FDraftService\.cs%23Fixture\.Drafting\.DraftService\.SystemPrompt/)
  const left = page.getByRole('button', { name: 'Left side: v1' })
  const right = page.getByRole('button', { name: 'Right side: v2' })
  await expect(left).toHaveClass(/\bhl\b/)
  await expect(right).toHaveClass(/\bhl\b/)
  await expect(page.locator('.hl')).toHaveCount(2)

  // a click moves the outline on to the compare link
  await left.click()
  await expect(page.getByRole('link', { name: /Compare v1 → v2/ })).toHaveClass(/\bhl\b/)
  await expect(page.locator('.hl')).toHaveCount(1)
})

test('guide: the drafts and assistant steps outline Edit and the Assistant tab', async ({ page }) => {
  const { repo_id } = JSON.parse(readFileSync(join(E2E, 'fixture.json'), 'utf-8')) as Fixture
  await page.goto('/#/guide')
  await page.getByRole('link', { name: 'Show me: the Edit button' }).click()
  await expect(page).toHaveURL(new RegExp(`#/repos/${repo_id}\\?.*hl=edit`))
  await expect(page.getByRole('link', { name: 'Edit', exact: true })).toHaveClass(/\bhl\b/)
  await expect(page.locator('.hl')).toHaveCount(1)

  await page.goBack()
  // the fixture server runs the fake assistant (--assist), so the step links to its tab
  await page.getByRole('link', { name: 'Show me: the Assistant tab' }).click()
  await expect(page).toHaveURL(/hl=assist/)
  await expect(page.getByRole('button', { name: 'Assistant' })).toHaveClass(/\bhl\b/)
  await expect(page.locator('.hl')).toHaveCount(1)
})
