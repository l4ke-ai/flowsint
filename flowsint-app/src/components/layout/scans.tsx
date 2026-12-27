import { useQuery } from '@tanstack/react-query'
import { AlertTriangle, CheckCircle2, HelpCircle, Loader2, XCircle, Zap } from 'lucide-react'
import { queryKeys } from '@/api/query-keys'
import { scanService } from '@/api/scan-service'
import { Button } from '@/components/ui/button'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { enricherTitle } from '@/lib/enricher-names'
import i18n, { t } from '@/i18n'
import { cn } from '@/lib/utils'
import { EventLevel } from '@/types'
import type { Scan } from '@/types/scan'

function outcome(scan: Scan) {
  switch (scan.status) {
    case EventLevel.PENDING:
    case EventLevel.RUNNING:
      return { label: t('Running'), Icon: Loader2, color: 'text-primary animate-spin' }
    case EventLevel.FAILED:
      return { label: t('Failed'), Icon: XCircle, color: 'text-destructive' }
    case EventLevel.WARNING:
      return { label: t('Partial result'), Icon: AlertTriangle, color: 'text-amber-500' }
    default:
      return scan.name
        ? { label: t('Completed'), Icon: CheckCircle2, color: 'text-green-600' }
        : { label: t('Outcome unknown'), Icon: HelpCircle, color: 'text-muted-foreground' }
  }
}

function details(scan: Scan) {
  if (scan.error) return scan.error
  if (scan.status === EventLevel.FAILED || scan.status === EventLevel.WARNING)
    return t('The scan did not state the reason. See the console.')
  if (scan.status === EventLevel.COMPLETED && !scan.name)
    return t('Launched in an older version, which did not record failures.')
  return null
}

const isRunning = (scan: Scan) =>
  scan.status === EventLevel.PENDING || scan.status === EventLevel.RUNNING

export function ScanList({ scans }: { scans: Scan[] }) {
  if (!scans.length)
    return <p className="p-3 text-sm text-muted-foreground">{t('No scans yet.')}</p>
  return (
    <ul className="max-h-96 overflow-y-auto divide-y">
      {scans.map((scan) => {
        const { label, Icon, color } = outcome(scan)
        const text = details(scan)
        return (
          <li key={scan.id} className="p-3 text-xs space-y-1">
            <div className="flex items-center gap-2">
              <Icon aria-hidden className={cn('h-3.5 w-3.5 shrink-0', color)} />
              <span className="font-medium truncate" title={scan.name ?? undefined}>
                {scan.name ? enricherTitle(scan.name) : t('Unnamed scan')}
              </span>
              <span className="ml-auto shrink-0">{label}</span>
            </div>
            {scan.started_at && (
              <time dateTime={scan.started_at} className="block text-muted-foreground">
                {new Date(scan.started_at).toLocaleString(i18n.language)}
              </time>
            )}
            {text && (
              <p className="max-h-32 overflow-y-auto whitespace-pre-wrap break-words text-muted-foreground">
                {text}
              </p>
            )}
          </li>
        )
      })}
    </ul>
  )
}

export function ScansButton({ sketchId }: { sketchId: string }) {
  const { data: scans, isError } = useQuery({
    queryKey: queryKeys.scans.bySketch(sketchId),
    queryFn: () => scanService.getSketchScans(sketchId),
    refetchInterval: 2500
  })
  // The scans come latest first
  const shown = scans?.find(isRunning) ?? scans?.[0]
  const { label, Icon, color } = shown ? outcome(shown) : { label: '', Icon: Zap, color: '' }

  return (
    <Popover>
      <PopoverTrigger asChild>
        <Button variant="ghost" size="sm" className="h-6 gap-1 text-xs hover:bg-accent">
          <Icon aria-hidden strokeWidth={1.4} className={cn('h-3 w-3', color)} />
          <span>
            {t('Scans')} ({scans?.length ?? '-'}){label && `: ${label}`}
          </span>
        </Button>
      </PopoverTrigger>
      <PopoverContent side="top" align="start" className="w-96 p-0">
        {isError && !scans ? (
          <p className="p-3 text-sm text-destructive">{t('Could not load the scans.')}</p>
        ) : (
          <ScanList scans={scans ?? []} />
        )}
      </PopoverContent>
    </Popover>
  )
}
