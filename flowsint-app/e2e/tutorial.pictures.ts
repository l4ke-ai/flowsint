/**
 * Takes the pictures of docs/tutorial: `yarn tutorial:pictures`.
 * It goes the way of the tutorial. If a step of it is gone, no picture is taken.
 */
import { fileURLToPath } from 'node:url'
import { expect, test, type Locator, type Page } from '@playwright/test'
import {
  chooseEnricher,
  chooseFinding,
  importButton,
  launch,
  nextFindings,
  PASSWORD,
  register,
  REPORT
} from './steps'

const IMAGES = fileURLToPath(new URL('../../docs/tutorial/images/', import.meta.url))

test.use({ viewport: { width: 1360, height: 820 }, colorScheme: 'dark' })
test.setTimeout(240_000)

/** A picture with a frame around what the reader has to press. */
async function picture(page: Page, name: string, ...pressed: Locator[]) {
  // Animations of dialogs and of the camera of the graph
  await page.waitForTimeout(900)
  const boxes = []
  for (const locator of pressed) boxes.push(await locator.boundingBox())
  await page.evaluate((frames) => {
    for (const box of frames) {
      if (!box) throw new Error('nothing to frame')
      const frame = document.createElement('div')
      frame.className = 'tutorial-frame'
      frame.style.cssText = `position:fixed;z-index:99999;pointer-events:none;border:2px solid #ff2d55;border-radius:8px;left:${box.x - 4}px;top:${box.y - 4}px;width:${box.width + 8}px;height:${box.height + 8}px`
      document.body.append(frame)
    }
  }, boxes)
  await page.screenshot({ path: `${IMAGES}${name}.png` })
  await page.evaluate(() => document.querySelectorAll('.tutorial-frame').forEach((f) => f.remove()))
}

const button = (page: Page, name: string | RegExp) => page.getByRole('button', { name })
const inDialog = (page: Page, name: string) =>
  page.getByRole('dialog').getByRole('button', { name })
const list = (page: Page) => page.getByRole('tabpanel', { name: 'Сущности' })
/** The list draws only what is seen, so look for the node first. */
async function openNode(page: Page, label: string, type: string) {
  await list(page).getByRole('searchbox').fill(label)
  await list(page)
    .getByRole('button', { name: `${label} ${type}`, exact: true })
    .click()
  await list(page).getByRole('searchbox').fill('')
}
const finished = (page: Page, scans: number) =>
  expect(page.getByText(`Сканирования (${scans}): Выполнено`)).toBeVisible()
const closeToasts = async (page: Page) => {
  await page.mouse.move(700, 400)
  await expect(page.locator('[data-sonner-toast]')).toHaveCount(0, { timeout: 20_000 })
}

test('pictures of the tutorial', async ({ page }) => {
  await page.goto('/register')
  await page.getByLabel('Имя пользователя').fill('student')
  await page.getByLabel('Email').fill('student@example.com')
  await page.getByLabel('Пароль', { exact: true }).fill(PASSWORD)
  await page.getByLabel('Подтвердите пароль').fill(PASSWORD)
  await picture(page, '01-register', button(page, 'Зарегистрироваться'))
  await register(page)

  await page.goto('/dashboard/vault')
  await button(page, 'Добавить API-ключ').first().click()
  await page.getByRole('dialog').getByRole('textbox').first().fill('OPENROUTER_API_KEY')
  await picture(page, '02-vault', page.getByRole('dialog').getByRole('textbox').first())
  await page.keyboard.press('Escape')

  await page.goto('/dashboard')
  const create = page.getByText('Новое расследование').first()
  await picture(page, '03-dashboard', create)
  await create.click()
  await page.getByRole('dialog').getByRole('textbox').first().fill('Проверка по анкете')
  await inDialog(page, 'Создать расследование').click()
  const sketch = page.getByText('Создать скетч').first()
  await closeToasts(page)
  await picture(page, '04-investigation', sketch)
  await sketch.click()
  await page.getByRole('dialog').getByRole('textbox').first().fill('Анкета')
  await button(page, 'Сохранить').click()
  await page.waitForURL(/\/graph\//)

  const load = button(page, 'Загрузить анкету Himera Search')
  await closeToasts(page)
  await picture(page, '05-empty-graph', load)
  await load.click()
  await picture(page, '06-report')
  await page.locator('input[type=file]').first().setInputFiles(REPORT)
  await expect(page.getByText(/Шаг 1 из 2|Шаг 2 из 2/)).toBeVisible()
  await picture(page, '07-progress')
  await expect(importButton(page)).toBeVisible({ timeout: 60_000 })
  await picture(page, '08-preview', importButton(page))
  await page.getByRole('tab', { name: /Связи/ }).click()
  await picture(page, '09-preview-links')
  await importButton(page).click()
  await expect(nextFindings(page)).toBeVisible()
  await closeToasts(page)
  await picture(page, '10-imported', nextFindings(page))

  await nextFindings(page)
    .getByRole('button', { name: /^Почта/ })
    .click()
  await picture(page, '11-emails', page.getByRole('dialog').getByText('petrov.ps@example.com'))
  await page.keyboard.press('Escape')
  await chooseFinding(page, 'Почта', 'petrov.ps@example.com')
  await picture(page, '12-email', button(page, 'Обогатить').first())
  await chooseEnricher(page, 'Домен почты')
  await page
    .getByRole('dialog')
    .getByText('Домен почты', { exact: true })
    .evaluate((e) => e.scrollIntoView({ block: 'center' }))
  await picture(
    page,
    '13-choose-enricher',
    page.getByRole('dialog').getByText('Домен почты', { exact: true }),
    inDialog(page, 'Запустить обогатитель')
  )
  await launch(page)
  await finished(page, 1)
  await closeToasts(page)
  await picture(page, '14-console', page.getByText('Сканирования (1): Выполнено'))

  await openNode(page, 'example.com', 'домен')
  await chooseEnricher(page, 'IP-адреса домена')
  await launch(page)
  await finished(page, 2)
  await openNode(page, '192.0.2.10', 'IP')
  await closeToasts(page)
  await picture(page, '15-address')

  await openNode(page, 'petrov.ps@example.com', 'email')
  await chooseEnricher(page, 'Имя пользователя из почты')
  await launch(page)
  await finished(page, 3)
  await openNode(page, 'petrov_ps', 'имя пользователя')
  await chooseEnricher(page, 'Аккаунты в соцсетях (Sherlock)')
  await launch(page)
  await finished(page, 4)
  await closeToasts(page)
  await picture(page, '16-accounts')

  // Two names that differ in one sign
  await list(page).getByRole('searchbox').fill('petrov')
  for (const label of ['petrov.ps', 'petrov_ps'])
    await list(page)
      .locator('div')
      .filter({ has: page.getByRole('checkbox') })
      .filter({ has: page.getByText(label, { exact: true }) })
      .filter({ hasText: 'имя пользователя' })
      .last()
      .getByRole('checkbox')
      .click()
  await page.getByText(/^Консоль/).click()
  await list(page).getByRole('searchbox').fill('')
  const connect = page.getByRole('button', { name: 'Связать', exact: true })
  await picture(page, '17-select', connect)
  await connect.click()
  await page.getByRole('dialog').getByRole('textbox').first().fill('SIMILAR_TO')
  await picture(page, '18-relation', inDialog(page, 'Создать'))
  await inDialog(page, 'Создать').click()
  const address = page.url()

  await page.goto('/dashboard/flows')
  const flow = button(page, 'Новый поток').first()
  await picture(page, '19-flows', flow)
  await flow.click()
  await closeToasts(page)
  const email = page.locator('[draggable=true]').filter({ hasText: 'Email' }).first()
  await email.scrollIntoViewIfNeeded()
  await picture(page, '20-flow-type', email)
  await email.dragTo(page.locator('.react-flow__pane'), { targetPosition: { x: 300, y: 300 } })
  const plus = page.locator('.react-flow__node button.rounded-full').last()
  await picture(page, '21-flow-plus', plus)
  await plus.click()
  await page.getByRole('dialog').getByText('Домен почты', { exact: true }).click()
  await page.waitForTimeout(1000)
  await plus.click()
  await page.getByRole('dialog').getByText('IP-адреса домена', { exact: true }).click()
  await page.waitForTimeout(1000)
  await page.locator('button:has(svg.lucide-save)').first().click()
  await page.getByRole('dialog').getByRole('textbox').first().fill('Где находится почта')
  await picture(page, '22-flow-save', inDialog(page, 'Сохранить поток'))
  await inDialog(page, 'Сохранить поток').click()
  await closeToasts(page)

  await page.goto(address)
  await openNode(page, 'p.petrov@example.org', 'email')
  await button(page, 'Обогатить').first().click()
  await page.getByRole('dialog').getByRole('tab', { name: 'Потоки' }).click()
  const saved = page.getByRole('dialog').getByText('Где находится почта').first()
  await saved.click()
  await picture(page, '23-flow-run', saved, inDialog(page, 'Запустить обогатитель'))
  await launch(page)
  await finished(page, 5)
  await closeToasts(page)
  await page.getByText('Сканирования (5): Выполнено').click()
  await picture(page, '24-scans')
  await page.keyboard.press('Escape')
  await page.getByText(/^Консоль/).click()
  await page.locator('button:has(svg.lucide-download)').first().click()
  await picture(page, '25-export')
  // Nothing is chosen after a reload, all is seen alike
  await page.reload()
  await expect(nextFindings(page)).toBeVisible()
  await page.waitForTimeout(2000)
  await picture(page, '26-final')
})
