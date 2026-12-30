import { Button } from '@/components/ui/button'
import { Terminal, Unlock } from 'lucide-react'
import { ModeToggle } from '../mode-toggle'
import { useLayoutStore } from '@/stores/layout-store'
import { Link, useParams } from '@tanstack/react-router'
import InfoDialog from './info'
import { ScansButton } from './scans'
import { memo } from 'react'
import { isMac } from '@/lib/utils'
import { t } from '@/i18n'
export const StatusBar = memo(() => {
  const { id, type } = useParams({ strict: false })
  const sketch_id = type === 'graph' ? id : undefined
  const isOpenConsole = useLayoutStore((s) => s.isOpenConsole)
  const toggleConsole = useLayoutStore((s) => s.toggleConsole)

  return (
    <div className="flex items-center bg-card h-8 px-2 text-xs text-muted-foreground">
      <div className="flex items-center gap-1">
        {sketch_id && (
          <>
            <Button
              variant="ghost"
              size="sm"
              className="h-6 gap-1 text-xs hover:bg-accent"
              onClick={toggleConsole}
            >
              <Terminal strokeWidth={1.4} className="h-3 w-3" />
              <span>
                {t('Console')} {isOpenConsole ? t('(Open)') : ''}{' '}
                <span className="text-[.7rem] opacity-60">
                  ({isMac ? '⌘' : 'ctrl'}
                  {t('D)')}
                </span>
              </span>
            </Button>
            <ScansButton sketchId={sketch_id} />
          </>
        )}
      </div>
      <div className="flex-1"></div>
      <div className="flex items-center gap-2">
        <Link to="/dashboard/vault">
          <Button variant="ghost" size="sm" className="h-6 gap-1 text-xs">
            <Unlock strokeWidth={1.4} className="h-3 w-3 opacity-60" />
            <span>{t('Vault')}</span>
          </Button>
        </Link>
        {/* <Button variant="ghost" size="sm" className="h-6 gap-1 text-xs">
                    <Trash strokeWidth={1.4} className="h-3 w-3 opacity-60" />
                    <span>Trash</span>
                </Button> */}
        {/* <Legend /> */}
        <InfoDialog />
        <ModeToggle />
      </div>
    </div>
  )
})
