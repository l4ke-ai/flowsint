import { t } from '@/i18n'

// Enrichers come from packages and user templates: one without a translation is
// shown under its own name. The prefixes keep the keys apart from other words.
const translated = (key: string, fallback: string) => {
  const text = t(key)
  return text === key ? fallback : text
}

export const enricherTitle = (name: string, fallback: string = name) =>
  translated(`enricher:${name}`, fallback)

export const paramTitle = (name: string) => translated(`param:${name}`, name)

export const matchesEnricher = (
  enricher: { name?: string; description?: string | null },
  search: string
) => {
  const query = search.toLowerCase().trim()
  const name = enricher.name ?? ''
  return [name, enricherTitle(name), enricher.description ?? ''].some((text) =>
    text.toLowerCase().includes(query)
  )
}
