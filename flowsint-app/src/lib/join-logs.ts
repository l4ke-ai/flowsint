import type { Event } from '@/types/event'

/** The last messages, those that came live and are in the history as well only once. */
export const joinLogs = (previous: Event[], live: Event[]) => {
  const known = new Set(previous.map((log) => log.id))
  return [...previous, ...live.filter((log) => !known.has(log.id))].slice(-100)
}
