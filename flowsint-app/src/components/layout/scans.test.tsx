import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import type { Scan } from '@/types/scan'
import { ScanList } from './scans'

const scan = (fields: Partial<Scan>): Scan => ({
  id: '1',
  sketch_id: null,
  name: 'domain_to_ip',
  status: 'COMPLETED',
  error: null,
  started_at: '2026-01-02T03:04:05Z',
  completed_at: null,
  ...fields
})
const text = (...scans: Scan[]) => renderToStaticMarkup(<ScanList scans={scans} />)

describe('ScanList', () => {
  it.each([
    ['PENDING', 'В очереди'],
    ['RUNNING', 'Выполняется'],
    ['COMPLETED', 'Выполнено'],
    ['WARNING', 'Частичный результат'],
    ['CANCELLED', 'Остановлено'],
    ['FAILED', 'Сбой']
  ])('names the status %s in words', (status, label) => {
    expect(text(scan({ status }))).toContain(`>${label}<`)
  })

  it.each(['WARNING', 'FAILED'])('tells why a scan is %s', (status) => {
    const html = text(scan({ status, error: '403 refused' }))
    expect(html).toContain('403 refused')
    expect(html).toContain('domain_to_ip')
  })

  it('points to the console when the reason is not saved', () => {
    expect(text(scan({ status: 'FAILED' }))).toContain('Посмотрите консоль')
  })

  it('does not call a scan of an older version completed', () => {
    const html = text(scan({ name: null }))
    expect(html).toContain('Итог неизвестен')
    expect(html).not.toContain('Выполнено')
  })

  it('keeps the failure of an older version', () => {
    expect(text(scan({ name: null, status: 'FAILED' }))).toContain('Сбой')
  })

  it('offers to stop only a queued or running scan, and only to who may edit', () => {
    const html = (status: string, onStop?: () => void) =>
      renderToStaticMarkup(<ScanList scans={[scan({ status })]} onStop={onStop} />)
    const stop = () => undefined
    expect(html('PENDING', stop)).toContain('Остановить')
    expect(html('RUNNING', stop)).toContain('Остановить')
    expect(html('COMPLETED', stop)).not.toContain('Остановить')
    expect(html('PENDING')).not.toContain('Остановить')
  })

  it('tells that there are no scans', () => {
    expect(text()).toContain('Сканирований пока нет')
  })
})
