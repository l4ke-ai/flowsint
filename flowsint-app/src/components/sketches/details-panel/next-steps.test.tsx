import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import type { Enricher, NextStep, NextSteps } from '@/types'
import { NextStepsList } from './next-steps'

const step = (fields: Partial<NextStep> = {}): NextStep => ({
  name: 'domain_to_ip',
  reason: 'Адресов на графе ещё нет',
  missing_keys: [],
  runs: 0,
  found: 0,
  failed_here: false,
  ...fields
})
const enricher = { name: 'domain_to_ip', description: 'Описание обогатителя' } as Enricher
const html = (fields: Partial<NextSteps>, enrichers = [enricher]) =>
  renderToStaticMarkup(
    <NextStepsList
      suggestions={{ source: 'ai', ai_error: null, steps: [step()], ...fields }}
      enrichers={enrichers}
      onLaunch={() => {}}
    />
  )

describe('NextStepsList', () => {
  it('shows the reason and tells that AI saw no values', () => {
    expect(html({})).toContain('Адресов на графе ещё нет')
    expect(html({})).toContain('без самих данных')
    expect(html({})).toContain('Описание обогатителя')
    expect(html({})).not.toContain('Нужен ключ')
    expect(html({})).not.toContain('запусков')
  })

  it.each([
    ['not_configured', 'ИИ не настроен'],
    ['failed', 'ИИ не ответил']
  ] as const)('does not pass rules off as AI: %s', (ai_error, note) => {
    const text = html({ source: 'rules', ai_error, steps: [step({ reason: null })] })
    expect(text).toContain(note)
    expect(text).toContain('Описание обогатителя')
  })

  it('warns of a missing key, a failure and tells the history', () => {
    const text = html({
      steps: [step({ missing_keys: ['WHOXY_API_KEY'], failed_here: true, runs: 5, found: 3 })]
    })
    expect(text).toContain('Нужен ключ: WHOXY_API_KEY')
    expect(text).toContain('уже завершался с ошибкой')
    expect(text).toContain('3 из 5')
  })

  it('cannot launch an enricher that is not in the list', () => {
    expect(html({}, [])).toContain('disabled')
    expect(html({})).not.toContain('disabled=""')
  })

  it('tells that everything has been launched', () => {
    expect(html({ steps: [] })).toContain('уже запускали')
  })
})
