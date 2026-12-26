type Properties = Record<string, unknown>

const isEmpty = (value: unknown): boolean =>
  value === null ||
  value === undefined ||
  value === '' ||
  (typeof value === 'object' && Object.values(value).every(isEmpty))

/**
 * What the server makes of the attributes when nodes are merged, see
 * merged_attributes in the graph service: the target keeps its values and takes
 * the attributes it does not have and the items missing in its lists.
 */
export function mergeProperties(target: Properties, others: Properties[]): Properties {
  const result = { ...target }
  for (const other of others) {
    for (const [name, value] of Object.entries(other)) {
      const own = result[name]
      if (isEmpty(own)) result[name] = value
      else if (Array.isArray(own) && Array.isArray(value)) {
        // Emails and phones are objects here, the server stores them as strings
        const known = new Set(own.map((item) => JSON.stringify(item)))
        result[name] = [...own, ...value.filter((item) => !known.has(JSON.stringify(item)))]
      }
    }
  }
  return result
}
