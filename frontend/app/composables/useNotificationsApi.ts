import type { NotificationItem, NotificationListResponse } from '~/types/api'

export function useNotificationsApi() {
  const { request } = useApi()

  return {
    list: (unreadOnly = false) =>
      request<NotificationListResponse>(
        `/api/v1/notifications?unread_only=${String(unreadOnly)}`
      ),
    read: (id: string) =>
      request<NotificationItem>(`/api/v1/notifications/${id}/read`, { method: 'POST' }),
    readAll: () =>
      request<{ updated: number }>('/api/v1/notifications/read-all', { method: 'POST' })
  }
}
