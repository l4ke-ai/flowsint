import { describe, expect, it } from 'vitest'
import { mergeProperties } from './merge-properties'

// The same cases as in flowsint-core/tests/core/graph/test_merge_nodes.py
describe('mergeProperties', () => {
  it.each([
    [{ a: '1' }, [{ a: '2', b: '3' }], { a: '1', b: '3' }],
    [{ a: '' }, [{ a: '2' }], { a: '2' }],
    [{ a: [] }, [{ a: ['2'] }], { a: ['2'] }],
    [{ a: 0, b: false }, [{ a: 5, b: true }], { a: 0, b: false }],
    [{ a: ['1', '2'] }, [{ a: ['2', '3'] }], { a: ['1', '2', '3'] }],
    [
      { a: [{ email: '1' }] },
      [{ a: [{ email: '1' }, { email: '2' }] }],
      { a: [{ email: '1' }, { email: '2' }] }
    ],
    [{}, [{ a: 'first' }, { a: 'second' }], { a: 'first' }],
    [{ a: { city: 'Paris' } }, [{ a: { city: 'Rome', zip: '1' } }], { a: { city: 'Paris' } }],
    [{ a: '' }, [{ a: { city: 'Rome' } }], { a: { city: 'Rome' } }]
  ])('%j + %j', (target, others, expected) => {
    expect(mergeProperties(target, others)).toEqual(expected)
  })
})
