/** One line for an item of a list property: an email, an address, a raw record. */
export function itemText(item: unknown): string {
  if (typeof item !== 'object' || item === null) return String(item)
  const { nodeLabel } = item as { nodeLabel?: unknown }
  return typeof nodeLabel === 'string' && nodeLabel ? nodeLabel : JSON.stringify(item)
}

/** The list after its lines were edited: items that stay keep all their data. */
export function itemsOfTexts(items: unknown, texts: string[]): unknown[] {
  const known = Array.isArray(items) ? items : []
  return texts.map((text) => known.find((item) => itemText(item) === text) ?? text)
}
