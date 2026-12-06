import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { expect, test } from '@playwright/test'
import { E2E } from '../playwright.config'

type Fixture = { name: string; sha: string }

test('the start page shows the opened repository with its branch and short sha', async ({ page }) => {
  const fixture = JSON.parse(readFileSync(join(E2E, 'fixture.json'), 'utf-8')) as Fixture
  const errors: string[] = []
  page.on('console', (message) => {
    if (message.type() === 'error') errors.push(message.text())
  })
  await page.goto('/')
  const row = page.getByRole('listitem').filter({ hasText: fixture.name })
  await expect(row).toContainText(`main · ${fixture.sha.slice(0, 7)}`)
  expect(errors).toEqual([])
  // an inline icon: without one the browser asks the API server for /favicon.ico and logs a 404
  await expect(page.locator('link[rel="icon"]')).toHaveAttribute('href', /^data:image\/svg\+xml,/)
})
