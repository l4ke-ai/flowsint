/** The graph as it is on the screen, null if another view is open. */
export function graphPicture(): HTMLCanvasElement | null {
  const graph = document.querySelector<HTMLCanvasElement>(
    '[data-graph-container] .force-graph-container canvas'
  )
  if (!graph?.width || !graph.height) return null
  const picture = document.createElement('canvas')
  picture.width = graph.width
  picture.height = graph.height
  const context = picture.getContext('2d')
  if (!context) return null
  // The graph itself is transparent: light labels of the dark theme need its background
  context.fillStyle = getComputedStyle(document.body).backgroundColor
  context.fillRect(0, 0, picture.width, picture.height)
  context.drawImage(graph, 0, 0)
  return picture
}
