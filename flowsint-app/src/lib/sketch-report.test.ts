import { describe, expect, it } from 'vitest'
import { reportPdf, sketchReport, type ExportedSketch } from './sketch-report'

const PIXEL =
  'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=='
const NOW = new Date('2026-01-02T03:04:05Z')

const sketch: ExportedSketch = {
  sketch: { id: 's', title: 'Проверка', description: 'Выдуманное дело' },
  nodes: [
    {
      id: '1',
      nodeType: 'individual',
      nodeLabel: 'Анна Примерова',
      nodeProperties: {
        nodeKey: 'internal-key',
        full_name: 'Анна Примерова',
        aliases: ['Аня', 'Анечка'],
        is_active: false,
        phone: null,
        note: ''
      }
    },
    { id: '2', nodeType: 'organization', nodeLabel: 'ООО «Пример»', nodeProperties: {} }
  ],
  edges: ['стр. 1', 'стр. 2'].map((evidence) => ({
    id: evidence,
    source: '1',
    target: '2',
    label: 'WORKED_AT',
    confidence_level: 80,
    properties: { evidence }
  }))
}

const text = (data: ExportedSketch, picture?: string) =>
  JSON.stringify(sketchReport(data, NOW, picture).content)

describe('sketchReport', () => {
  it('has every object with the attributes that have a value', () => {
    const report = text(sketch)
    for (const part of ['Анна Примерова', 'Полное имя', 'Аня\\nАнечка', 'Нет', 'ООО «Пример»']) {
      expect(report).toContain(part)
    }
    expect(report).not.toContain('internal-key')
    expect(report).not.toContain('phone')
    expect(report).not.toContain('note')
  })

  it('has every relationship with its evidence', () => {
    const report = text(sketch)
    expect(report.split('Анна Примерова — WORKED_AT — ООО «Пример»')).toHaveLength(3)
    for (const part of ['стр. 1', 'стр. 2', '80%', 'Основание']) expect(report).toContain(part)
  })

  it('breaks long values, they would leave the page', () => {
    const hash = 'ab'.repeat(32)
    const [node] = sketch.nodes
    const report = text({
      ...sketch,
      nodes: [{ ...node, nodeProperties: { full_name: 'Анна', hash } }]
    })
    expect(report).toContain(`{"text":"${hash}","wordBreak":"break-all"}`)
    expect(report).toContain('{"text":"Анна"}')
  })

  it('has the picture only when there is one', () => {
    expect(text(sketch)).not.toContain('"image"')
    expect(text(sketch, PIXEL)).toContain(PIXEL)
  })

  it('becomes a PDF, also without objects', async () => {
    for (const data of [sketch, { ...sketch, nodes: [], edges: [] }]) {
      const blob = await reportPdf(sketchReport(data, NOW, PIXEL))
      expect(await blob.slice(0, 5).text()).toBe('%PDF-')
    }
  })
})
