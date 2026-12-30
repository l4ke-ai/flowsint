import { expect, it } from 'vitest'
import { typeTitle } from './type-names'

it.each([
  ['Domain', 'Домен'],
  ['Technology', 'Технология'],
  ['SocialAccount', 'Аккаунт в соцсети'],
  ['MyOwnType', 'MyOwnType']
])('%s is shown as %s', (name, title) => expect(typeTitle(name)).toBe(title))
