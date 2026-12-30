import { describe, expect, it } from 'vitest'
import type { Enricher, GraphEdge, GraphNode } from '@/types'
import { explorableTypes, groupFindings, readyFirst } from './findings'

const node = (id: string, nodeType: string, nodeProperties = {}) =>
  ({ id, nodeType, nodeLabel: id, nodeProperties }) as unknown as GraphNode
const edge = (source: unknown, target: unknown) => ({ source, target }) as unknown as GraphEdge
const enricher = (name: string, input: string, params_schema: object[] = []) =>
  ({ name, inputs: { type: input }, params_schema }) as unknown as Enricher

const himera = { source: 'himera' }
const subject = node('subject', 'individual', { ...himera, himera_subject_link: 'subject' })
const EXPLORABLE = new Set(['email', 'phone', 'username', 'individual'])

describe('groupFindings', () => {
  it('groups what can be explored, what leads further first', () => {
    const nodes = [node('+7', 'phone'), node('note', 'event'), node('a@b.c', 'Email')]
    const groups = groupFindings(nodes, [], EXPLORABLE)
    expect(groups.map((g) => g.type)).toEqual(['email', 'phone'])
  })

  it('tells what the report does not link to its subject, and puts it last', () => {
    const namesake = node('other@b.c', 'email', himera)
    const own = node('own@b.c', 'email', himera)
    const [emails] = groupFindings([subject, namesake, own], [edge(subject, own)], EXPLORABLE)
    expect(emails.findings.map((f) => [f.node.id, f.ofSubject])).toEqual([
      ['own@b.c', true],
      ['other@b.c', false]
    ])
  })

  it('does not doubt nodes that are not of a report', () => {
    const [emails] = groupFindings([subject, node('my@b.c', 'email')], [], EXPLORABLE)
    expect(emails.findings[0].ofSubject).toBe(true)
  })

  it('has nothing to offer for an empty graph', () => {
    expect(groupFindings([], [], EXPLORABLE)).toEqual([])
  })
})

describe('explorableTypes', () => {
  it('leaves out enrichers that take anything', () => {
    const types = explorableTypes([enricher('a', 'Email'), enricher('n8n_connector', 'Any')])
    expect([...types]).toEqual(['email'])
  })
})

describe('readyFirst', () => {
  it('puts those that need a key after the others', () => {
    const key = { name: 'K', type: 'vaultSecret', required: true }
    const optional = { ...key, required: false }
    const all = [
      enricher('paid', 'Email', [key]),
      enricher('b', 'Email'),
      enricher('a', 'Email', [optional])
    ]
    expect(readyFirst(all).map((e) => [e.enricher.name, e.needsKey])).toEqual([
      ['b', false],
      ['a', false],
      ['paid', true]
    ])
  })
})
