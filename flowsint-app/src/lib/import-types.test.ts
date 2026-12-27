import { describe, expect, it } from 'vitest'
import type { ActionItem } from './action-items'
import { dataForType, findImportType, importTypes } from './import-types'

const item = (type: string, label: string, fields: string[] = [], children?: ActionItem[]) =>
  ({ type, label, fields: fields.map((name) => ({ name })), children }) as unknown as ActionItem

const types = importTypes([
  item('category', 'Общие', [], [item('Individual', 'Физическое лицо', ['label', 'first_name'])]),
  item('category', 'Организация', [], [item('Organization', 'Организация')]),
  item('category', 'Личности', [], [item('Organization', 'Организация')]),
  item('Email', 'Email')
])

describe('importTypes', () => {
  it('keeps the name the server knows next to the translated label', () => {
    expect(types.map(({ type, label }) => [type, label])).toEqual([
      ['Individual', 'Физическое лицо'],
      ['Organization', 'Организация'],
      ['Email', 'Email']
    ])
  })

  it('has the fields of the form without the label', () => {
    expect(types[0].fields).toEqual(['first_name'])
  })

  it('finds the type of a file by its name, not by the label', () => {
    expect(findImportType(types, 'individual')?.label).toBe('Физическое лицо')
    expect(findImportType(types, 'Организация')).toBeUndefined()
  })
})

describe('dataForType', () => {
  const username = { type: 'Username', label: 'Имя', fields: ['value', 'platform'], main: 'value' }

  it('names the entity of the new type and drops the fields it does not have', () => {
    expect(dataForType(username, { first_name: 'Пётр', platform: 'vk' }, 'Пётр')).toEqual({
      value: 'Пётр',
      platform: 'vk',
      nodeLabel: 'Пётр'
    })
  })

  it('keeps the main field that is already filled in', () => {
    expect(dataForType(username, { value: 'petr' }, 'Пётр').value).toBe('petr')
  })
})
