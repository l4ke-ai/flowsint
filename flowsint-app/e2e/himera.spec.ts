import { expect, test, type Page } from '@playwright/test'
import {
  analyseReport,
  chooseEnricher,
  chooseFinding,
  createInvestigation,
  createSketch,
  importButton,
  launch,
  nextFindings,
  PASSWORD,
  register
} from './steps'

const NODES_OF_REPORT = 21
const count = (page: Page, nodes: number) =>
  expect(page.getByText(new RegExp(`^${nodes}\\s*узл`)).first()).toBeVisible()
const inList = (page: Page, label: string) => page.getByText(label, { exact: true })

test('from a report to what an enricher found, and back to it later', async ({ page }) => {
  const errors: string[] = []
  page.on('response', (r) => {
    if (r.url().includes('/api/') && r.status() >= 400) errors.push(`${r.status()} ${r.url()}`)
  })

  const streams: string[] = []
  page.on('request', (r) => {
    if (/\/events\/sketch\/[^/]+\/stream$/.test(r.url())) streams.push(r.url())
  })

  const email = await register(page)
  await createInvestigation(page, 'Проверка по анкете')
  await createSketch(page, 'Анкета')

  await test.step('the report is analysed and imported', async () => {
    await analyseReport(page)
    await importButton(page).click()
    await count(page, NODES_OF_REPORT)
    await expect(nextFindings(page)).toBeVisible()
  })

  await test.step('a namesake does not pass for the subject', async () => {
    await nextFindings(page)
      .getByRole('button', { name: /^Почта/ })
      .click()
    const mark = 'Анкета не связывает это с её субъектом'
    const emails = page.getByRole('dialog').getByRole('button')
    await expect(emails.filter({ hasText: 'p.petrov@example.org' })).toContainText(mark)
    await expect(emails.filter({ hasText: 'petrov.ps@example.com' })).not.toContainText(mark)
    await page.keyboard.press('Escape')
  })

  await test.step('an email of the report is enriched', async () => {
    await chooseFinding(page, 'Почта', 'petrov.ps@example.com')
    await chooseEnricher(page, 'Профиль Gravatar')
    await launch(page)
    await count(page, NODES_OF_REPORT + 1)
    await expect(page.getByText('Сканирования (1): Выполнено')).toBeVisible()
    // The launch opened the console. A second connection would lose what came meanwhile
    expect(streams).toHaveLength(1)
  })

  await test.step('the same enrichment again adds nothing', async () => {
    await chooseEnricher(page, 'Профиль Gravatar')
    await launch(page)
    await expect(page.getByText('Сканирования (2): Выполнено')).toBeVisible()
    await count(page, NODES_OF_REPORT + 1)
  })

  await test.step('everything is there after signing in again', async () => {
    const address = page.url()
    await page.evaluate(() => localStorage.clear())
    await page.goto('/login')
    await page.getByLabel('Email').fill(email)
    await page.getByLabel('Пароль').fill(PASSWORD)
    await page.getByRole('button', { name: 'Войти' }).click()
    await page.waitForURL(/dashboard/)
    await page.goto(address)
    await count(page, NODES_OF_REPORT + 1)
    await expect(inList(page, 'petrov.ps@example.com').first()).toBeVisible()
  })

  expect(errors).toEqual([])
})
