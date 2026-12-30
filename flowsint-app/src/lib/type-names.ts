import { t } from '@/i18n'

/** The name of a type of entities as a title: "Domain" -> "Домен". */
export function typeTitle(name: string): string {
  if (t(name) !== name) return t(name)
  const word = t(name.toLowerCase())
  return word === name.toLowerCase() ? name : word.charAt(0).toUpperCase() + word.slice(1)
}
