import { describe, expect, it } from 'vitest'
import type { Event } from '@/types/event'
import { joinLogs } from './join-logs'

const logs = (...ids: string[]) => ids.map((id) => ({ id }) as Event)
const ids = (events: Event[]) => events.map((event) => event.id)

describe('joinLogs', () => {
  it('shows a message of both the history and the stream once', () => {
    expect(ids(joinLogs(logs('a', 'b'), logs('b', 'c')))).toEqual(['a', 'b', 'c'])
  })

  it('keeps the last hundred', () => {
    const many = Array.from({ length: 120 }, (_, i) => String(i))
    expect(ids(joinLogs(logs(...many), logs('new')))).toEqual([...many.slice(-99), 'new'])
  })
})
