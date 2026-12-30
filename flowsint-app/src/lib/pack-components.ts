interface Point {
  id: string
  x: number
  y: number
}

interface Block {
  width: number
  height: number
  /** Relative to the top left corner of the block */
  points: Point[]
}

// Between two parts of the graph
const GAP = 40
// Room for a node and its label
const CELL = { width: 100, height: 36 }

/**
 * Puts the parts of a graph that nothing connects side by side.
 *
 * Forces push such parts away without an end, and the whole graph has to be shown so
 * small that nothing can be read. Every part keeps the shape it has. Nodes without
 * links come in rows below, in the order they are given.
 */
export function packComponents(
  points: Point[],
  links: { source: string; target: string }[],
  aspect: number
): Point[] {
  const parts = components(points, links)
  const single = parts.filter((part) => part.length === 1).flat()
  const blocks = parts
    .filter((part) => part.length > 1)
    .map(toBlock)
    .sort((a, b) => b.height - a.height)

  // The width with which the whole is shown the largest
  const area = blocks.reduce(
    (sum, block) => sum + (block.width + GAP) * (block.height + GAP),
    single.length * CELL.width * CELL.height
  )
  const widest = Math.max(CELL.width, ...blocks.map((block) => block.width))
  let best = arrange(blocks, single, widest)
  for (const share of [0.6, 0.8, 1, 1.2, 1.4, 1.6, 1.8, 2]) {
    const width = Math.sqrt(area * aspect) * share
    if (width <= widest) continue
    const next = arrange(blocks, single, width)
    if (scale(next, aspect) > scale(best, aspect)) best = next
  }
  return best.points
}

interface Arrangement {
  width: number
  height: number
  points: Point[]
}

const scale = ({ width, height }: Arrangement, aspect: number) =>
  Math.min(aspect / width, 1 / height)

/** Rows not wider than the width, each in the middle. */
function arrange(blocks: Block[], single: Point[], width: number): Arrangement {
  const rows: { blocks: Block[]; width: number }[] = []
  for (const block of blocks) {
    const row = rows[rows.length - 1]
    if (row && row.width + GAP + block.width <= width) {
      row.blocks.push(block)
      row.width += GAP + block.width
    } else {
      rows.push({ blocks: [block], width: block.width })
    }
  }

  const points: Point[] = []
  let y = 0
  for (const row of rows) {
    let x = -row.width / 2
    for (const block of row.blocks) {
      for (const point of block.points) {
        points.push({ id: point.id, x: x + point.x, y: y + point.y })
      }
      x += block.width + GAP
    }
    // The tallest is the first
    y += row.blocks[0].height + GAP
  }

  const columns = Math.max(1, Math.floor(width / CELL.width))
  for (let start = 0; start < single.length; start += columns) {
    const row = single.slice(start, start + columns)
    row.forEach((point, index) => {
      points.push({ id: point.id, x: (index - (row.length - 1) / 2) * CELL.width, y })
    })
    y += CELL.height
  }

  const cells = single.length ? Math.min(columns, single.length) * CELL.width : 0
  return {
    width: Math.max(cells, ...rows.map((row) => row.width)),
    height: y,
    points
  }
}

function components(points: Point[], links: { source: string; target: string }[]): Point[][] {
  const root = new Map(points.map((point) => [point.id, point.id]))
  const find = (id: string): string => {
    let top = id
    while (root.get(top) !== top) top = root.get(top) as string
    // The next search is shorter
    for (let next = id; next !== top; ) {
      const above = root.get(next) as string
      root.set(next, top)
      next = above
    }
    return top
  }
  for (const { source, target } of links) {
    if (root.has(source) && root.has(target)) root.set(find(source), find(target))
  }
  const parts = new Map<string, Point[]>()
  for (const point of points) {
    const top = find(point.id)
    const part = parts.get(top)
    if (part) part.push(point)
    else parts.set(top, [point])
  }
  return [...parts.values()]
}

function toBlock(part: Point[]): Block {
  const [left, right] = range(part.map((point) => point.x))
  const [top, bottom] = range(part.map((point) => point.y))
  return {
    width: right - left,
    height: bottom - top,
    points: part.map((point) => ({ id: point.id, x: point.x - left, y: point.y - top }))
  }
}

// Not Math.min(...values): a large graph has more values than a call takes
const range = (values: number[]) =>
  values.reduce(([min, max], v) => [Math.min(min, v), Math.max(max, v)], [Infinity, -Infinity])
