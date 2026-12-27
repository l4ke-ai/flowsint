import { describe, expect, it } from 'vitest'
import { enricherTitle, matchesEnricher, paramTitle } from './enricher-names'

describe('enricher names', () => {
  it('translates the names of enrichers and parameters', () => {
    expect(enricherTitle('individual_to_court_cases')).toBe('Судебные дела')
    expect(paramTitle('regions')).toBe('Регионы')
    // The same word is translated differently elsewhere
    expect(paramTitle('field')).toBe('Вид дел')
  })

  it('shows an unknown enricher under its own name', () => {
    expect(enricherTitle('my-template')).toBe('my-template')
    expect(enricherTitle('Domain', 'DomainType')).toBe('DomainType')
    expect(paramTitle('my_param')).toBe('my_param')
  })

  it('finds an enricher by both names and by the description', () => {
    const enricher = { name: 'individual_to_court_cases', description: 'Ищет на сайтах судов' }
    for (const query of ['СУДЕБНЫЕ', 'court', ' сайтах ']) {
      expect(matchesEnricher(enricher, query)).toBe(true)
    }
    expect(matchesEnricher(enricher, 'паспорт')).toBe(false)
    expect(matchesEnricher({}, 'паспорт')).toBe(false)
  })
})
