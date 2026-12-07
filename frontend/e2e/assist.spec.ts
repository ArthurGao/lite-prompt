import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { expect, test } from '@playwright/test'
import { E2E } from '../playwright.config'

type Fixture = { repo_id: string }
const fixture = () => JSON.parse(readFileSync(join(E2E, 'fixture.json'), 'utf-8')) as Fixture

// The fixture server's assistant (backend tests/e2e/fixture_server.py --assist) is lite-model's
// FakeModel in local mode: no code, a fixed answer (verdict "mixed", one issue quoting "only")
// and a fixed follow-up. No model is called.
test('P9b: review a change, ask one follow-up, the input closes', async ({ page }) => {
  const { repo_id } = fixture()
  await page.goto(`/#/repos/${repo_id}`)
  const versions = page.getByRole('list', { name: 'Versions' })
  await expect(versions.getByRole('listitem')).toHaveCount(3)
  await page.getByRole('button', { name: 'Left side: v1' }).click()
  await page.getByRole('button', { name: 'Right side: v3' }).click()
  await page.getByRole('link', { name: /Compare v1 → v3/ }).click()
  await expect(page).toHaveURL(/compare\?.*left_path=prompts%2Fanswer\.j2/)
  await expect(page.getByLabel('Diff summary')).toContainText('v1 ')

  await page.getByRole('button', { name: 'Assistant' }).click()
  const panel = page.getByRole('complementary', { name: 'Assistant' })
  await expect(panel.getByText('local · 100 left today')).toBeVisible()
  await panel.getByRole('button', { name: 'Review this change' }).click()

  await expect(panel.getByTestId('verdict')).toHaveText('mixed')
  await expect(panel).toContainText('The change keeps answers to the sources and names the reader.')
  const issue = panel.getByTestId('issue')
  await expect(issue).toHaveCount(1)
  await expect(issue.getByTestId('severity')).toHaveText('medium')
  await issue.getByRole('button', { name: 'only' }).click()
  await expect(issue.getByText('not found in the text')).toHaveCount(0) // "only" is in v3's line
  await expect(panel.getByTestId('answer-footer')).toHaveText('fake-model')
  await expect(panel.getByText('local · 99 left today')).toBeVisible()

  await panel.getByPlaceholder('Ask a follow-up…').fill('why?')
  await panel.getByRole('button', { name: 'Ask', exact: true }).click()
  await expect(panel.getByText('Follow-up answer.')).toBeVisible()
  await expect(panel.getByPlaceholder('Ask a follow-up…')).toHaveCount(0)
  await expect(panel.getByText('Press the button again to start over')).toBeVisible()
  // the diff stayed where it was
  await expect(page.locator('ins', { hasText: 'only' }).first()).toBeVisible()
})

// The fake answers every ask with the same result, whose rewrite is this text.
const REWRITE = 'You answer only from the sources below, {{ title }}.\nIf they do not answer, say so.\n语气：简洁。\n'

test('P9c: Suggest improvements on v3 → Use as draft → the editor reviews the draft', async ({ page }) => {
  const { repo_id } = fixture()
  await page.goto(`/#/repos/${repo_id}?path=prompts%2Fanswer.j2`)
  const shown = page.getByRole('region', { name: 'Version', exact: true })
  await expect(shown).toContainText('v3 ')

  await page.getByRole('button', { name: 'Assistant' }).click()
  const panel = page.getByRole('complementary', { name: 'Assistant' })
  await expect(panel.getByText(/^local · \d+ left today$/)).toBeVisible() // the P9b test spent some
  await panel.getByRole('button', { name: 'Suggest improvements' }).click()
  await expect(panel.getByLabel('Suggested rewrite')).toHaveText(REWRITE)
  await panel.getByRole('button', { name: 'Use as draft' }).click()

  // no draft yet: made at once on v3, and opened in the editor
  await expect(page).toHaveURL(/\/draft\?.*path=prompts%2Fanswer\.j2/)
  await expect(page.getByRole('textbox', { name: 'Draft text' })).toHaveValue(REWRITE)
  await expect(page.getByText(/based on v3/)).toBeVisible()

  await page.getByRole('button', { name: 'Assistant' }).click()
  const editorPanel = page.getByRole('complementary', { name: 'Assistant' })
  await expect(editorPanel.getByText(/^local · \d+ left today$/)).toBeVisible()
  await editorPanel.getByRole('button', { name: 'Review this change' }).click()
  await expect(editorPanel.getByTestId('verdict')).toHaveText('mixed')
  await expect(editorPanel.getByTestId('answer-footer')).toHaveText('fake-model') // a draft's answer is never cached
})
