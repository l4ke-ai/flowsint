import { memo, useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { ChevronRight, X } from 'lucide-react'
import { enricherService } from '@/api/enricher-service'
import { Button } from '@/components/ui/button'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { usePermissions } from '@/hooks/use-can'
import { t } from '@/i18n'
import { explorableTypes, groupFindings, type FindingGroup } from '@/lib/findings'
import { useGraphStore } from '@/stores/graph-store'

const SHOWN = 5

function Group({ type, findings }: FindingGroup) {
  const [open, setOpen] = useState(false)
  const setCurrentNodeId = useGraphStore((s) => s.setCurrentNodeId)
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button variant="secondary" size="sm" className="h-7 rounded-full px-3 text-xs">
          {t(`finding:${type}`) === `finding:${type}` ? t(type) : t(`finding:${type}`)}
          <span className="text-muted-foreground">{findings.length}</span>
        </Button>
      </PopoverTrigger>
      <PopoverContent side="top" className="w-80 p-1">
        <ul className="max-h-72 overflow-y-auto">
          {findings.map(({ node, ofSubject }) => (
            <li key={node.id}>
              <button
                className="flex w-full items-center gap-2 rounded px-3 py-2 text-left text-sm hover:bg-accent"
                onClick={() => {
                  setCurrentNodeId(node.id)
                  setOpen(false)
                }}
              >
                <span className="min-w-0 flex-1">
                  <span className="block truncate">{node.nodeLabel}</span>
                  {!ofSubject && (
                    <span className="block text-xs text-muted-foreground">
                      {t('The report does not link it to its subject')}
                    </span>
                  )}
                </span>
                <ChevronRight className="size-4 shrink-0 opacity-50" />
              </button>
            </li>
          ))}
        </ul>
      </PopoverContent>
    </Popover>
  )
}

/** What in the graph can be explored next. Hidden while a node is chosen. */
export const NextFindings = memo(function NextFindings() {
  const nodes = useGraphStore((s) => s.nodes)
  const edges = useGraphStore((s) => s.edges)
  const busy = useGraphStore((s) => Boolean(s.currentNodeId) || s.selectedNodes.length > 0)
  const { canEdit } = usePermissions()
  const [closed, setClosed] = useState(false)
  const { data: enrichers } = useQuery({
    queryKey: ['enrichers', 'all'],
    queryFn: () => enricherService.get()
  })
  const groups = useMemo(
    () => groupFindings(nodes, edges, explorableTypes(enrichers ?? [])).slice(0, SHOWN),
    [nodes, edges, enrichers]
  )

  if (!canEdit || closed || busy || !groups.length) return null
  return (
    <section
      aria-label={t('What to explore next')}
      className="absolute bottom-3 left-1/2 z-40 flex max-w-[60%] -translate-x-1/2 flex-wrap items-center justify-center gap-1.5 rounded-xl border bg-card px-3 py-2 shadow-sm"
    >
      <span className="mr-1 text-sm font-medium">{t('What to explore next')}</span>
      {groups.map((group) => (
        <Group key={group.type} {...group} />
      ))}
      <Button
        variant="ghost"
        size="icon"
        className="size-6"
        aria-label={t('Close')}
        onClick={() => setClosed(true)}
      >
        <X className="size-3.5 opacity-60" />
      </Button>
    </section>
  )
})
