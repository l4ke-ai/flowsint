import { useCallback } from 'react'
import { useGraphStore } from '@/stores/graph-store'
import { useKeyboardShortcut } from '@/hooks/use-keyboard-shortcut'

export const useKeyboardEvents = () => {
  const setSelectedNodes = useGraphStore((s) => s.setSelectedNodes)
  const filteredNodes = useGraphStore((s) => s.filteredNodes)

  const handleCheckAll = useCallback(() => {
    setSelectedNodes(filteredNodes)
  }, [filteredNodes, setSelectedNodes])

  useKeyboardShortcut({
    key: 'a',
    ctrlOrCmd: true,
    callback: handleCheckAll
  })
}
