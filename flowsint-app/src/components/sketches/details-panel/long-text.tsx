import { useState } from 'react'
import { Textarea } from '@/components/ui/textarea'

// One line of the card holds much less; an input would also remove the line breaks
export const isLongText = (value: unknown): value is string =>
  typeof value === 'string' && (value.length > 80 || value.trim().includes('\n'))

export function LongText({ value, onBlur }: { value: string; onBlur?: (value: string) => void }) {
  const [draft, setDraft] = useState(value)

  // Adjusted during render rather than in an effect.
  const [prevValue, setPrevValue] = useState(value)
  if (value !== prevValue) {
    setPrevValue(value)
    setDraft(value)
  }

  return (
    <Textarea
      value={draft}
      readOnly={!onBlur}
      onChange={(e) => setDraft(e.target.value)}
      onBlur={() => draft !== value && onBlur?.(draft)}
      className="max-h-96 min-h-9 overflow-y-auto px-2 py-1 text-sm"
    />
  )
}
