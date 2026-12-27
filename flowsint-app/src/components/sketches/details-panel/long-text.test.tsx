import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { isLongText, LongText } from './long-text'

describe('isLongText', () => {
  it.each([
    ['Договор\nИНН', true],
    ['а'.repeat(81), true],
    ['а'.repeat(80), false],
    ['Договор\n', false],
    [null, false],
    [81, false]
  ])('%j: %s', (value, expected) => expect(isLongText(value)).toBe(expected))
})

describe('LongText', () => {
  it('keeps the line breaks', () => {
    expect(renderToStaticMarkup(<LongText value={'Договор\nИНН'} />)).toContain('Договор\nИНН')
  })

  it('is read only for those who may not edit', () => {
    expect(renderToStaticMarkup(<LongText value="а" />)).toContain('readOnly')
    expect(renderToStaticMarkup(<LongText value="а" onBlur={() => {}} />)).not.toContain('readOnly')
  })
})
