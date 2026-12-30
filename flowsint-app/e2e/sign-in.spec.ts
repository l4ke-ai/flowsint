import { expect, test, type Page } from '@playwright/test'
import { PASSWORD, register } from './steps'

async function signIn(page: Page, email: string, password: string) {
  await page.goto('/login')
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Пароль').fill(password)
  await page.getByRole('button', { name: 'Войти' }).click()
}

test('a user can sign out on all devices at once', async ({ page, browser }) => {
  const email = await register(page)
  const other = await (await browser.newContext()).newPage()
  await signIn(other, email, 'wrong')
  await expect(other.getByText('Неверная почта или пароль')).toBeVisible()
  await signIn(other, email, PASSWORD)
  await other.waitForURL(/dashboard/)

  await page.goto('/dashboard/profile')
  await page.getByRole('button', { name: 'Выйти на всех устройствах' }).click()

  await page.waitForURL(/login/)
  await other.goto('/dashboard/profile')
  await other.waitForURL(/login/)
  await other.close()
})
