import { describe, expect, it } from 'vitest'
import { himeraMessage } from './himera-messages'

describe('himeraMessage', () => {
  // As flowsint-himera writes them
  it.each([
    [
      'the PDF states it may be truncated; the TXT version can contain more records',
      'В PDF сказано, что он может быть урезан. В версии TXT записей может быть больше.'
    ],
    [
      'contains 2 Cyrillic look-alike character(s); Latin form needs review',
      'Среди латинских букв есть русские: 2. Проверьте значение.'
    ],
    ['downgraded to candidate: unverified entity', 'только кандидат: сущность не подтверждена'],
    ['page 7 outside record pages 2-3', 'страница 7 вне записи (страницы 2–3)'],
    [
      'ValidationError: OPENROUTER_API_KEY is not configured (add it to the Vault or the environment)',
      'Нет ключа OPENROUTER_API_KEY. Добавьте его в «Хранилище».'
    ],
    [
      'BudgetExceededError: Processing budget exceeded: spent $0.4100, in flight $0.0000, next call estimated $0.2000, limit $0.50',
      'Достигнут предел стоимости, потрачено $0.4100. Его задаёт HIMERA_MAX_COST_USD.'
    ]
  ])('%s', (text, words) => expect(himeraMessage(text)).toBe(words))

  it('shows an unknown message as it is', () => {
    expect(himeraMessage('429 Too Many Requests: {{retry}}')).toBe(
      '429 Too Many Requests: {{retry}}'
    )
  })
})
