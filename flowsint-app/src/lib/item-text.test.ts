import { expect, it } from 'vitest'
import { itemText, itemsOfTexts } from './item-text'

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

it('keeps the data of the items that stay in the list', () => {
  const phone = { nodeLabel: '+12025550123', carrier: 'X' }

  expect(itemsOfTexts([phone, { nodeLabel: '+1' }], ['+12025550123', '+2'])).toEqual([phone, '+2'])
  expect(itemsOfTexts(undefined, ['a'])).toEqual(['a'])
})
