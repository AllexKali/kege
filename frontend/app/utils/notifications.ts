import type { NotificationItem } from '~/types/api'

/** Строит ссылку по нормализованному контракту уведомлений. */
export function notificationTarget(item: Pick<NotificationItem, 'entity_type' | 'entity_id'>): string | null {
  if (!item.entity_id) {
    return null
  }
  if (item.entity_type === 'attempt') {
    return `/dashboard/results/${encodeURIComponent(item.entity_id)}`
  }
  return null
}
