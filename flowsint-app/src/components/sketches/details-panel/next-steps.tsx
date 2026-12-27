import { useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { KeyRound, Lightbulb, Play, TriangleAlert } from 'lucide-react'
import { enricherService } from '@/api/enricher-service'
import { Button } from '@/components/ui/button'
import {
  EnricherParamsSheet,
  type PendingEnricherLaunch
} from '@/components/sketches/enricher-params-sheet'
import { useLaunchEnricher } from '@/hooks/use-launch-enricher'
import { capitalizeFirstLetter } from '@/lib/utils'
import type { Enricher, NextSteps } from '@/types'

import { enricherTitle } from '@/lib/enricher-names'
import { t } from '@/i18n'

const sourceNote = ({ source, ai_error }: NextSteps) => {
  if (source === 'ai') return t('Suggested by AI. It saw no values, only types and history.')
  return ai_error === 'not_configured'
    ? t('Suggested by rules and history: AI is not configured.')
    : t('Suggested by rules and history: AI did not answer.')
}

export function NextStepsList({
  suggestions,
  enrichers,
  onLaunch
}: {
  suggestions: NextSteps
  enrichers: Enricher[]
  onLaunch: (enricher: Enricher) => void
}) {
  if (suggestions.steps.length === 0) {
    return (
      <p className="text-xs text-muted-foreground">
        {t('Everything that fits this node has already been launched.')}
      </p>
    )
  }
  return (
    <div className="space-y-2">
      <ol className="space-y-2">
        {suggestions.steps.map((step) => {
          const enricher = enrichers.find((e) => e.name === step.name)
          return (
            <li key={step.name} className="flex items-start gap-2 rounded-md border p-2">
              <div className="min-w-0 flex-1 space-y-1 text-xs">
                <div className="font-medium break-words" title={step.name}>
                  {enricherTitle(step.name)}
                </div>
                {step.reason && <p className="break-words">{step.reason}</p>}
                {/* The model may leave out a limit, such as "France only" */}
                <p className="break-words text-muted-foreground">{enricher?.description}</p>
                {step.missing_keys.length > 0 && (
                  <p className="flex items-center gap-1 text-muted-foreground">
                    <KeyRound className="size-3 shrink-0" />
                    {t('Needs a key: {{keys}}', { keys: step.missing_keys.join(', ') })}
                  </p>
                )}
                {step.failed_here && (
                  <p className="flex items-center gap-1 text-muted-foreground">
                    <TriangleAlert className="size-3 shrink-0" />
                    {t('Failed on this node before')}
                  </p>
                )}
                {step.runs > 0 && (
                  <p className="text-muted-foreground">
                    {t('Found something in {{found}} of {{runs}} launches', {
                      found: step.found,
                      runs: step.runs
                    })}
                  </p>
                )}
              </div>
              <Button
                size="icon"
                variant="ghost"
                className="size-7 shrink-0"
                disabled={!enricher}
                aria-label={t('Launch {{name}}', { name: enricherTitle(step.name) })}
                onClick={() => enricher && onLaunch(enricher)}
              >
                <Play className="size-3.5" />
              </Button>
            </li>
          )
        })}
      </ol>
      <p className="text-xs text-muted-foreground">{sourceNote(suggestions)}</p>
    </div>
  )
}

export default function NextStepsPanel({
  sketchId,
  nodeId,
  nodeType
}: {
  sketchId: string
  nodeId: string
  nodeType: string
}) {
  const { launchEnricher } = useLaunchEnricher()
  const [pending, setPending] = useState<PendingEnricherLaunch | null>(null)
  // Asked by a button only: every question to the model may cost money
  const ask = useMutation({ mutationFn: () => enricherService.getNextSteps(sketchId, nodeId) })
  const { data: enrichers = [] } = useQuery({
    queryKey: ['enrichers', nodeType],
    queryFn: () => enricherService.get(capitalizeFirstLetter(nodeType)),
    enabled: ask.isSuccess
  })

  const handleLaunch = (enricher: Enricher) => {
    if (enricher.params_schema?.length) {
      setPending({
        enricherName: enricher.name,
        paramsSchema: enricher.params_schema,
        nodeIds: [nodeId]
      })
    } else {
      launchEnricher([nodeId], enricher.name, sketchId)
    }
  }

  return (
    <>
      <Button
        variant="outline"
        size="sm"
        className="rounded-full h-8 gap-1.5 px-4 text-sm"
        disabled={ask.isPending}
        onClick={() => ask.mutate()}
      >
        <Lightbulb className="size-3.5" strokeWidth={1.7} />
        {ask.isPending ? t('Thinking...') : t("What's next?")}
      </Button>
      {ask.isError && <p className="text-xs text-destructive">{t('Could not get suggestions.')}</p>}
      {ask.data && !ask.isPending && (
        <div className="max-h-72 overflow-y-auto">
          <NextStepsList suggestions={ask.data} enrichers={enrichers} onLaunch={handleLaunch} />
        </div>
      )}
      <EnricherParamsSheet
        pending={pending}
        onOpenChange={(open) => !open && setPending(null)}
        onSubmit={(params) => {
          if (pending) launchEnricher(pending.nodeIds, pending.enricherName, sketchId, params)
          setPending(null)
        }}
      />
    </>
  )
}
