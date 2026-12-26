import { expect, it } from 'vitest'
import { itemText } from './item-text'

it.each([
  ['a', 'a'],
  [5, '5'],
  [null, 'null'],
  [{ nodeLabel: 'a@example.com', email: 'a@example.com' }, 'a@example.com'],
  [{ nodeLabel: null, code: 1 }, '{"nodeLabel":null,"code":1}'],
  [['x', 1], '["x",1]']
])('%j is shown as %s', (item, text) => {
  expect(itemText(item)).toBe(text)
})
