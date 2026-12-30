import { describe, expect, it } from 'vitest'
import { packComponents } from './pack-components'

const at = (id: string, x = 0, y = 0) => ({ id, x, y })
const byId = (points: { id: string; x: number; y: number }[]) =>
  Object.fromEntries(points.map((point) => [point.id, point]))
const distance = (a: { x: number; y: number }, b: { x: number; y: number }) =>
  Math.hypot(a.x - b.x, a.y - b.y)

describe('packComponents', () => {
  it('keeps the shape of a part and brings the parts together', () => {
    const packed = byId(
      packComponents(
        [at('a', 0, 0), at('b', 30, 40), at('c', 9000, 9000), at('d', 9000, 9060)],
        [
          { source: 'a', target: 'b' },
          { source: 'c', target: 'd' }
        ],
        1
      )
    )
    expect(distance(packed.a, packed.b)).toBeCloseTo(50)
    expect(distance(packed.c, packed.d)).toBeCloseTo(60)
    expect(distance(packed.a, packed.c)).toBeLessThan(200)
  })

  it('puts nodes without links in rows below, none on another', () => {
    const single = Array.from({ length: 30 }, (_, n) => at(`n${n}`, n * 5000, -n * 5000))
    const packed = packComponents(
      [at('a'), at('b', 100, 100), ...single],
      [{ source: 'a', target: 'b' }],
      1.5
    )
    const points = byId(packed)
    const rows = packed.filter((point) => point.id.startsWith('n'))
    expect(packed).toHaveLength(32)
    for (const point of rows) {
      expect(point.y).toBeGreaterThan(Math.max(points.a.y, points.b.y))
      for (const other of rows)
        if (other !== point) expect(distance(point, other)).toBeGreaterThan(30)
    }
  })

  it('is about as wide as the window', () => {
    const single = Array.from({ length: 400 }, (_, n) => at(`n${n}`))
    const packed = packComponents(single, [], 2)
    const width = Math.max(...packed.map((p) => p.x)) - Math.min(...packed.map((p) => p.x))
    const height = Math.max(...packed.map((p) => p.y)) - Math.min(...packed.map((p) => p.y))
    expect(width / height).toBeGreaterThan(1.6)
    expect(width / height).toBeLessThan(2.4)
  })

  it('takes a link to a node that is not shown, one node and none', () => {
    expect(packComponents([], [], 1)).toEqual([])
    expect(packComponents([at('a')], [{ source: 'a', target: 'hidden' }], 1)).toHaveLength(1)
  })

  it('takes a large graph', () => {
    const points = Array.from({ length: 200_000 }, (_, n) => at(`n${n}`, n, n % 7))
    const links = points.slice(1, 100_000).map((p, n) => ({ source: points[n].id, target: p.id }))
    expect(packComponents(points, links, 1.5)).toHaveLength(points.length)
  })
})
