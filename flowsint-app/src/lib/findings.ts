import type { Enricher, GraphEdge, GraphNode } from '@/types'

/** A node that can be explored further. */
export interface Finding {
  node: GraphNode
  /** False if the report has a subject and says nothing about the node being theirs. */
  ofSubject: boolean
}

export interface FindingGroup {
  type: string
  findings: Finding[]
}

// What usually leads further comes first, the rest follows in the alphabetical order
const ORDER = ['email', 'username', 'phone', 'organization', 'identifier', 'domain', 'ip']
const place = (type: string) => {
  const index = ORDER.indexOf(type)
  return index < 0 ? ORDER.length : index
}

/** Types that an enricher made for them can explore, without the ones that take anything. */
export function explorableTypes(enrichers: Enricher[]): Set<string> {
  return new Set(
    enrichers.map((e) => e.inputs?.type?.toLowerCase()).filter((type) => type && type !== 'any')
  )
}

// The graph library replaces the ID of an end with the node itself
const idOf = (end: unknown) =>
  typeof end === 'object' && end !== null ? (end as { id: string }).id : (end as string)

export function groupFindings(
  nodes: GraphNode[],
  edges: GraphEdge[],
  explorable: Set<string>
): FindingGroup[] {
  const subjects = new Set(
    nodes
      .filter((n) => n.nodeProperties?.himera_subject_link === 'subject')
      .map((n) => n.id as string)
  )
  const theirs = new Set(subjects)
  for (const edge of edges) {
    const [source, target] = [idOf(edge.source), idOf(edge.target)]
    if (subjects.has(source)) theirs.add(target)
    if (subjects.has(target)) theirs.add(source)
  }

  const groups = new Map<string, Finding[]>()
  for (const node of nodes) {
    const type = node.nodeType.toLowerCase()
    if (!explorable.has(type)) continue
    const fromReport = node.nodeProperties?.source === 'himera'
    const ofSubject = !fromReport || !subjects.size || theirs.has(node.id as string)
    groups.set(type, [...(groups.get(type) ?? []), { node, ofSubject }])
  }
  return [...groups]
    .map(([type, findings]) => ({
      type,
      findings: findings.sort((a, b) => Number(b.ofSubject) - Number(a.ofSubject))
    }))
    .sort((a, b) => place(a.type) - place(b.type) || a.type.localeCompare(b.type))
}

const needsKey = (enricher: Enricher) =>
  Boolean(enricher.params_schema?.some((p) => p.type === 'vaultSecret' && p.required))

/** Those that can be launched at once come first, the order is the same otherwise. */
export function readyFirst(enrichers: Enricher[]): { enricher: Enricher; needsKey: boolean }[] {
  return enrichers
    .map((enricher) => ({ enricher, needsKey: needsKey(enricher) }))
    .sort((a, b) => Number(a.needsKey) - Number(b.needsKey))
}
