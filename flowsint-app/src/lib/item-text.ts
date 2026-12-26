/** One line for an item of a list property: an email, an address, a raw record. */
export function itemText(item: unknown): string {
  if (typeof item !== 'object' || item === null) return String(item)
  const { nodeLabel } = item as { nodeLabel?: unknown }
  return typeof nodeLabel === 'string' && nodeLabel ? nodeLabel : JSON.stringify(item)
}
