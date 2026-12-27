import { useRef, useState } from 'react'
import { Upload } from 'lucide-react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { sketchService } from '@/api/sketch-service'
import { t } from '@/i18n'

const MAX_BYTES = 100 * 1024 * 1024

interface UploadFileProps {
  sketchId: string
  onUploaded: (properties: Record<string, unknown>) => void
}

export function UploadFile({ sketchId, onUploaded }: UploadFileProps) {
  const input = useRef<HTMLInputElement>(null)
  const [uploading, setUploading] = useState(false)

  const upload = async (file: File) => {
    setUploading(true)
    try {
      if (file.size > MAX_BYTES) throw new Error('The file is larger than 100 MB')
      onUploaded(await sketchService.uploadFile(sketchId, file))
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error)
      toast.error(t('Could not upload the file: {{error}}', { error: t(message) }))
    } finally {
      setUploading(false)
    }
  }

  return (
    <div className="mb-4 space-y-2 text-center text-sm text-muted-foreground">
      <input
        ref={input}
        type="file"
        className="hidden"
        onChange={(event) => {
          const file = event.target.files?.[0]
          event.target.value = '' // The same file can be chosen again
          if (file) void upload(file)
        }}
      />
      <Button
        type="button"
        className="w-full"
        disabled={uploading}
        onClick={() => input.current?.click()}
      >
        <Upload className="h-4 w-4" />
        {uploading ? t('Uploading...') : t('Upload a file')}
      </Button>
      <p>{t('Up to 100 MB. It is stored in your Flowsint for enrichers.')}</p>
      <p>{t('or describe a file without uploading it')}</p>
    </div>
  )
}
