import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { expect, test } from '@playwright/test'
import { E2E } from '../playwright.config'

type Fixture = { name: string; sha: string; repo_id: string }
const fixture = () => JSON.parse(readFileSync(join(E2E, 'fixture.json'), 'utf-8')) as Fixture

test('P1: open a repo, pick a prompt, read an old version', async ({ page }) => {
  const { repo_id, name } = fixture()
  await page.goto('/')
  await page.getByRole('link', { name: new RegExp(name) }).click()
  const prompts = page.getByRole('navigation', { name: 'Prompts' }).or(page.getByLabel('Prompts'))
  await expect(prompts.getByText('answer.j2')).toBeVisible()
  await expect(page).toHaveURL(new RegExp(`#/repos/${repo_id}`))
  const versions = page.getByRole('list', { name: 'Versions' })
  await expect(versions.getByRole('listitem')).toHaveCount(3)
  await expect(versions).toContainText('v0.1.0') // the release mark sits on v2
  await versions.getByRole('link', { name: /^v1 / }).click()
  const shown = page.getByRole('region', { name: 'Version', exact: true })
  await expect(shown).toContainText('You answer from the sources below.')
  await expect(shown).toContainText('≈ 6 tokens (o200k)') // FakeCounter: words
})

test('P3: compare v1 and v3 shows word highlights and the new variable', async ({ page }) => {
  const { repo_id } = fixture()
  await page.goto(`/#/repos/${repo_id}`)
  const versions = page.getByRole('list', { name: 'Versions' })
  await expect(versions.getByRole('listitem')).toHaveCount(3)
  await page.getByRole('button', { name: 'Left side: v1' }).click()
  await page.getByRole('button', { name: 'Right side: v3' }).click()
  await page.getByRole('link', { name: /Compare v1 → v3/ }).click()
  await expect(page).toHaveURL(/compare/)
  await expect(page.locator('ins', { hasText: 'only' }).first()).toBeVisible()
  await expect(page.locator('ins', { hasText: '{{ title }}' }).first()).toBeVisible()
  await expect(page.getByLabel('Variable changes')).toContainText('title')
  await page.getByRole('group', { name: 'Diff layout' }).getByRole('link', { name: 'Unified' }).click()
  await expect(page).toHaveURL(/view=unified/)
  await expect(page.locator('ins', { hasText: '语气' }).first()).toBeVisible()
})

test('P7: a prompt written in code is listed under its file, with versions and a diff', async ({ page }) => {
  const { repo_id } = fixture()
  await page.goto(`/#/repos/${repo_id}`)
  const inFile = page.getByRole('list', { name: 'Prompts in src/DraftService.cs' })
  await expect(inFile.getByRole('link')).toHaveCount(1) // the log message is not a prompt
  await inFile.getByRole('link', { name: /DraftService\.SystemPrompt, line 5, score 0\.86, static/ }).click()
  await expect(page).toHaveURL(/path=src%2FDraftService\.cs%23Fixture\.Drafting\.DraftService\.SystemPrompt/)
  const versions = page.getByRole('list', { name: 'Versions' })
  await expect(versions.getByRole('listitem')).toHaveCount(2)
  const shown = page.getByRole('region', { name: 'Version', exact: true })
  await expect(shown).toContainText('You are a drafting assistant. Answer only from the sources.')
  await shown.getByText('Code around it').click()
  await expect(shown.getByRole('list', { name: 'Code around the string' })).toContainText(
    'private const string SystemPrompt',
  )
  await page.getByRole('button', { name: 'Left side: v1' }).click()
  await page.getByRole('button', { name: 'Right side: v2' }).click()
  await page.getByRole('link', { name: /Compare v1 → v2/ }).click()
  await expect(page.locator('ins', { hasText: 'only' }).first()).toBeVisible()
})
