import type { Content, TDocumentDefinitions } from 'pdfmake/interfaces'
import { t } from '@/i18n'
import { itemText } from '@/lib/item-text'
import type { GraphEdge, GraphNode } from '@/types/graph'

/** What `/export?format=json` gives. */
export type ExportedSketch = {
  sketch: { id: string; title: string; description: string | null }
  nodes: Pick<GraphNode, 'id' | 'nodeType' | 'nodeLabel' | 'nodeProperties'>[]
  edges: GraphEdge[]
}

// Shown as the heading, or of no use to a reader
const HIDDEN = new Set(['nodeKey', 'nodeLabel', 'sketch_id'])
// The width of the text on a page
const WIDTH = 515

function valueText(value: unknown): string {
  if (typeof value === 'boolean') return value ? t('Yes') : t('No')
  if (Array.isArray(value)) return value.map(itemText).join('\n')
  return itemText(value)
}

// Attributes are translated with spaces, properties of relationships as they are
function fieldTitle(name: string): string {
  const title = t(name)
  return title === name ? t(name.replace(/_/g, ' ')) : title
}

/** Text that stays on the page: a long hash or address has nowhere else to break. */
function wrapped(text: string) {
  return /\S{40}/.test(text) ? { text, wordBreak: 'break-all' as const } : { text }
}

/** The fields that have a value, as rows of a table. */
function fields(properties: Record<string, unknown>): string[][] {
  return Object.entries(properties)
    .filter(([name, value]) => !HIDDEN.has(name) && value !== null && value !== undefined)
    .map(([name, value]) => [fieldTitle(name), valueText(value)])
    .filter(([, text]) => text.trim())
}

function entry(title: string, properties: Record<string, unknown>): Content {
  const rows = fields(properties)
  const heading: Content = { ...wrapped(title), style: 'entry' }
  if (rows.length === 0) return heading
  return {
    layout: 'lightHorizontalLines',
    table: {
      widths: [140, '*'],
      // On every page the entry takes, and never alone at the bottom of one.
      // pageBreakBefore would lay out the whole report again for each break
      headerRows: 1,
      keepWithHeaderRows: 1,
      body: [
        [{ ...heading, colSpan: 2 }, ''],
        ...rows.map(([name, text]) => [{ text: name, color: '#666666' }, wrapped(text)])
      ]
    }
  }
}

function edgeFields(edge: GraphEdge): Record<string, unknown> {
  const { date, caption, weight, confidence_level: confidence, properties } = edge
  return {
    date,
    caption,
    weight,
    confidence: confidence === undefined || confidence === null ? null : `${confidence}%`,
    ...properties
  }
}

export function sketchReport(
  { sketch, nodes, edges }: ExportedSketch,
  createdAt: Date,
  picture?: string
): TDocumentDefinitions {
  const types = [...new Set(nodes.map((node) => node.nodeType))].sort()
  const byType = types.map((type) => ({
    type,
    items: nodes
      .filter((node) => node.nodeType === type)
      .sort((a, b) => a.nodeLabel.localeCompare(b.nodeLabel))
  }))
  const labels = new Map(nodes.map((node) => [node.id, node.nodeLabel]))
  const section = (text: string): Content => ({ text, style: 'section' })

  const content: Content[] = [
    { text: sketch.title, style: 'title' },
    ...(sketch.description
      ? [{ ...wrapped(sketch.description), margin: [0, 0, 0, 6] } as Content]
      : []),
    {
      text: `${createdAt.toLocaleString('ru-RU')} · ${t('Entities')}: ${nodes.length} · ${t('Relationships')}: ${edges.length}`,
      color: '#666666'
    }
  ]
  if (picture) {
    content.push({ image: picture, fit: [WIDTH, 380], alignment: 'center', margin: [0, 12, 0, 0] })
  }
  if (nodes.length) content.push(section(t('Entities')))
  for (const { type, items } of byType) {
    content.push({ text: `${t(type)} (${items.length})`, style: 'type' })
    content.push(...items.map((node) => entry(node.nodeLabel, node.nodeProperties)))
  }
  if (edges.length) content.push(section(t('Relationships')))
  for (const edge of edges) {
    const ends = [edge.source, edge.target].map((id) => labels.get(id) ?? id)
    content.push(entry(`${ends[0]} — ${t(edge.label)} — ${ends[1]}`, edgeFields(edge)))
  }

  return {
    info: { title: sketch.title, creator: 'Flowsint' },
    pageMargins: [40, 40, 40, 48],
    content,
    footer: (page, pages) => ({
      columns: [
        { text: sketch.title, noWrap: true },
        { text: `${page} / ${pages}`, alignment: 'right', width: 80 }
      ],
      margin: [40, 16, 40, 0],
      fontSize: 8,
      color: '#666666'
    }),
    defaultStyle: { fontSize: 9 },
    styles: {
      title: { fontSize: 18, bold: true, margin: [0, 0, 0, 4] },
      section: { fontSize: 14, bold: true, margin: [0, 16, 0, 4] },
      type: { fontSize: 11, bold: true, color: '#444444', margin: [0, 8, 0, 2] },
      entry: { fontSize: 10, bold: true, margin: [0, 6, 0, 2] }
    }
  }
}

export async function reportPdf(definition: TDocumentDefinitions): Promise<Blob> {
  // Two megabytes with the font: loaded only when a report is made
  const [{ default: pdfMake }, { default: fonts }] = await Promise.all([
    import('pdfmake/build/pdfmake'),
    import('pdfmake/build/vfs_fonts')
  ])
  pdfMake.addVirtualFileSystem(fonts)
  return pdfMake.createPdf(definition).getBlob()
}
