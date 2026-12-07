import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { expect, test } from '@playwright/test'
import { E2E } from '../playwright.config'

type Fixture = { open_path: string }

test('P8: open a local path from the home page and land on its prompts', async ({ page }) => {
  const { open_path } = JSON.parse(readFileSync(join(E2E, 'fixture.json'), 'utf-8')) as Fixture
  await page.goto('/')
  const input = page.getByRole('textbox', { name: 'Repository to open' })
  // local mode (the fixture server): a local path is accepted too
  await expect(input).toHaveAttribute('placeholder', 'owner/repo, a GitHub URL or a local path')
  await input.fill(`  ${open_path}  `)
  await input.press('Enter') // the browser's implicit submission, which jsdom lacks

  await expect(page).toHaveURL(/#\/repos\/[0-9a-f]+\?at=[0-9a-f]{40}$/)
  const prompts = page.getByRole('navigation', { name: 'Prompts' }).or(page.getByLabel('Prompts'))
  await expect(prompts.getByText('greet.txt')).toBeVisible()
  await expect(page.getByRole('banner')).toContainText('other-prompts')

  // back home, the opened repo is listed with the others
  await page.getByRole('link', { name: 'lite-prompt' }).click()
  await expect(page.getByRole('link', { name: 'other-prompts' })).toBeVisible()
  await expect(page.getByRole('alert')).toHaveCount(0)
})
