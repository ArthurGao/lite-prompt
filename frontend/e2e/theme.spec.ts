import { expect, test } from '@playwright/test'

// The page is light only (owner, 2026-12-07): a dark system setting must not darken it.
test.use({ colorScheme: 'dark' })

test('theme: a dark system setting still renders the light palette', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByRole('banner')).toBeVisible()
  const body = await page.evaluate(() => {
    const s = getComputedStyle(document.body)
    return { background: s.backgroundColor, color: s.color }
  })
  expect(body).toEqual({ background: 'rgb(238, 241, 244)', color: 'rgb(17, 24, 39)' })
})
