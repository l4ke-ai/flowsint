import { expect, test, type APIRequestContext } from '@playwright/test'
import { PASSWORD } from './steps'

const API = 'http://127.0.0.1:5052/api'

/** What is not under test here is prepared by requests. */
async function account(request: APIRequestContext, username: string) {
  const email = `${username}-${Date.now()}@example.com`
  await request.post(`${API}/auth/register`, { data: { email, username, password: PASSWORD } })
  const signedIn = await request.post(`${API}/auth/token`, {
    form: { username: email, password: PASSWORD }
  })
  const headers = { Authorization: `Bearer ${(await signedIn.json()).access_token}` }
  const create = async (path: string, data: object) => {
    const response = await request.post(`${API}${path}`, { data, headers })
    expect(response.ok(), await response.text()).toBe(true)
    return response.json()
  }
  return { email, create }
}

test('who may only read is not offered to change an empty graph', async ({ page, request }) => {
  const owner = await account(request, 'owner')
  const viewer = await account(request, 'viewer')
  const investigation = await owner.create('/investigations/create', {
    name: 'Дело',
    description: ''
  })
  const sketch = await owner.create('/sketches/create', {
    title: 'Пустой',
    description: '',
    investigation_id: investigation.id
  })
  await owner.create(`/investigations/${investigation.id}/collaborators`, {
    email: viewer.email,
    role: 'viewer'
  })

  await page.goto('/login')
  await page.getByLabel('Email').fill(viewer.email)
  await page.getByLabel('Пароль').fill(PASSWORD)
  await page.getByRole('button', { name: 'Войти' }).click()
  await page.waitForURL(/dashboard/)
  await page.goto(`/dashboard/investigations/${investigation.id}/graph/${sketch.id}`)

  await expect(page.getByText('В этом графе пока ничего нет.')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Загрузить анкету Himera Search' })).toHaveCount(0)
})
