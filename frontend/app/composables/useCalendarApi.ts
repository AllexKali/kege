import type { CalendarEventCreate, CalendarEventUpdate, CalendarItem } from '~/types/api'

export function useCalendarApi() {
  const { request } = useApi()

  return {
    list: (start: string, end: string) =>
      request<CalendarItem[]>('/api/v1/calendar', { query: { start, end } }),
    create: (body: CalendarEventCreate) =>
      request<CalendarItem>('/api/v1/calendar/events', { method: 'POST', body }),
    update: (id: number, body: CalendarEventUpdate) =>
      request<CalendarItem>(`/api/v1/calendar/events/${id}`, { method: 'PATCH', body }),
    remove: (id: number) =>
      request<null>(`/api/v1/calendar/events/${id}`, { method: 'DELETE' })
  }
}
