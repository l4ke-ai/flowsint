import { useLayoutStore } from '@/stores/layout-store'
import { useParams } from '@tanstack/react-router'
import { useEvents } from '@/hooks/use-events'
import { LogPanel } from './log-panel'
import { StatusBar } from './status-bar'
import { ResizableHandle, ResizablePanel } from '../ui/resizable'

/**
 * The status bar and the console. The messages are received here, open or not: a
 * launch opens the console, and what comes at that moment must not be lost.
 */
export const PersistentLogPanel = () => {
  const isOpenConsole = useLayoutStore((s) => s.isOpenConsole)
  const { id: openId, type } = useParams({ strict: false })
  // An analysis has an ID in the same place, but no scans
  const id = type === 'graph' ? openId : undefined
  const { logs, refetch } = useEvents(id)

  if (!id || !isOpenConsole) {
    return (
      <div className="h-8 shrink-0 border-t">
        <StatusBar />
      </div>
    )
  }

  return (
    <>
      <ResizableHandle />
      <ResizablePanel id="console" order={5} defaultSize={30} minSize={10} maxSize={50}>
        <div className="h-full overflow-hidden flex flex-col">
          <div className="h-8 shrink-0">
            <StatusBar />
          </div>
          <div className="flex-1 overflow-hidden">
            <LogPanel key={id} logs={logs} refetch={refetch} />
          </div>
        </div>
      </ResizablePanel>
    </>
  )
}
