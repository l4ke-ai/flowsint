import { fileURLToPath } from 'node:url'
import { expect, type Page } from '@playwright/test'

/** The invented report, the reader of the tutorial loads the same one. */
export const REPORT = fileURLToPath(new URL('../../docs/tutorial/demo-report.pdf', import.meta.url))
export const PASSWORD = 'student-pass-1'

export async function register(page: Page, email = `student-${Date.now()}@example.com`) {
  await page.goto('/register')
  await page.getByLabel('Имя пользователя').fill('student')
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Пароль', { exact: true }).fill(PASSWORD)
  await page.getByLabel('Подтвердите пароль').fill(PASSWORD)
  await page.getByRole('button', { name: 'Зарегистрироваться' }).click()
  await page.waitForURL(/dashboard/)
  return email
}

export async function createInvestigation(page: Page, name: string) {
  await page.getByText('Новое расследование').first().click()
  await page.getByRole('dialog').getByRole('textbox').first().fill(name)
  await page.getByRole('button', { name: 'Создать расследование' }).click()
}

export async function createSketch(page: Page, name: string) {
  await page.getByText('Создать скетч').first().click()
  await page.getByRole('dialog').getByRole('textbox').first().fill(name)
  await page.getByRole('button', { name: 'Сохранить' }).click()
  await page.waitForURL(/\/graph\//)
}

export async function analyseReport(page: Page) {
  await page.getByRole('button', { name: 'Загрузить анкету Himera Search' }).click()
  await page.locator('input[type=file]').first().setInputFiles(REPORT)
  await expect(importButton(page)).toBeVisible({ timeout: 60_000 })
}

export const importButton = (page: Page) =>
  page.getByRole('button', { name: /Импортировать сущностей/ })

export const nextFindings = (page: Page) =>
  page.getByRole('region', { name: 'Что исследовать дальше' })

/** Opens the card of a node that the bar offers to explore. */
export async function chooseFinding(page: Page, group: string, label: string) {
  await nextFindings(page)
    .getByRole('button', { name: new RegExp(`^${group}`) })
    .click()
  await page.getByRole('dialog').getByRole('button').filter({ hasText: label }).click()
}

export async function chooseEnricher(page: Page, name: string) {
  await page.getByRole('button', { name: 'Обогатить' }).first().click()
  await page.getByRole('dialog').getByText(name, { exact: true }).click()
}

export async function launch(page: Page) {
  await page.getByRole('dialog').getByRole('button', { name: 'Запустить обогатитель' }).click()
}
