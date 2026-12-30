import { expect, test } from '@playwright/test'
import { createInvestigation, createSketch, importButton, register, REPORT } from './steps'

test('an analysis can be stopped and begun again', async ({ page }) => {
  await register(page)
  await createInvestigation(page, 'Проверка по анкете')
  await createSketch(page, 'Анкета')
  const choose = () => page.locator('input[type=file]').first().setInputFiles(REPORT)

  await page.getByRole('button', { name: 'Загрузить анкету Himera Search' }).click()
  await choose()
  await page.getByRole('button', { name: 'Остановить', exact: true }).click()
  await expect(page.getByText('Разбор остановлен.').first()).toBeVisible()

  await page.getByRole('button', { name: 'Попробовать снова' }).click()
  await choose()
  await expect(importButton(page)).toBeVisible({ timeout: 60_000 })
  await importButton(page).click()

  // Both are among the scans
  await page.getByText('Сканирования (2): Выполнено').click()
  await expect(page.getByRole('dialog').getByText('Разбор анкеты Himera')).toHaveCount(2)
  await expect(page.getByRole('dialog').getByText('Остановлено')).toBeVisible()
})
