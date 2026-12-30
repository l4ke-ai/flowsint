import { Button } from '@/components/ui/button'
import { FileText, Plus, Upload } from 'lucide-react'
import { usePermissions } from '@/hooks/use-can'

import { t } from '@/i18n'
interface GraphEmptyStateProps {
  onOpenReport: () => void
  onOpenAddDialog: () => void
  onOpenImportDialog: () => void
  className?: string
  style?: React.CSSProperties
}

export const GraphEmptyState: React.FC<GraphEmptyStateProps> = ({
  onOpenReport,
  onOpenAddDialog,
  onOpenImportDialog,
  className = '',
  style
}) => {
  const { canEdit } = usePermissions()

  if (!canEdit) {
    return (
      <div className={`flex h-full w-full items-center justify-center ${className}`} style={style}>
        <p className="p-6 text-sm text-muted-foreground">{t('This graph is empty so far.')}</p>
      </div>
    )
  }

  return (
    <div className={`flex h-full w-full items-center justify-center ${className}`} style={style}>
      <div className="text-center text-muted-foreground max-w-md mx-auto p-6">
        <h3 className="text-lg font-semibold text-foreground mb-2">{t('Start with a report')}</h3>
        <p className="text-sm text-muted-foreground mb-6">
          {t(
            'Flowsint finds people, contacts and accounts in a Himera Search report and draws how they are related.'
          )}
        </p>
        <div className="flex flex-col items-stretch gap-3">
          <Button size="lg" onClick={onOpenReport}>
            <FileText />
            {t('Upload a Himera Search report')}
          </Button>
          <div className="flex justify-center gap-2 text-sm">
            <Button variant="ghost" size="sm" onClick={onOpenAddDialog}>
              <Plus />
              {t('Add by hand')}
            </Button>
            <Button variant="ghost" size="sm" onClick={onOpenImportDialog}>
              <Upload /> {t('From a TXT or JSON file')}
            </Button>
          </div>
        </div>
      </div>
    </div>
  )
}
