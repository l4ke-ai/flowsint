import { formatDistanceToNow } from 'date-fns'
import { ru } from 'date-fns/locale'

type Moment = string | number | Date

/** "2 часа назад" */
export const timeAgo = (value: Moment) =>
  formatDistanceToNow(new Date(value), { addSuffix: true, locale: ru })

/** "30 дек. 2026 г." */
export const shortDate = (value: Moment) =>
  new Date(value).toLocaleDateString('ru-RU', { day: 'numeric', month: 'short', year: 'numeric' })

/** "30 дек. 2026 г., 11:24" */
export const shortDateTime = (value: Moment) =>
  new Date(value).toLocaleString('ru-RU', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit'
  })
