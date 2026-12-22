import type {
  CalendarEventCreate,
  CalendarEventScope,
  CalendarEventUpdate,
  CalendarHomework,
  CalendarHomeworkCreate,
  CalendarHomeworkUpdate,
  CalendarItem,
  TutorHomeworkAttachment
} from '~/types/api'

export function useCalendarApi() {
  const { request } = useApi()

  return {
    list: (start: string, end: string) =>
      request<CalendarItem[]>('/api/v1/calendar', { query: { start, end } }),
    create: (body: CalendarEventCreate) =>
      request<CalendarItem>('/api/v1/calendar/events', { method: 'POST', body }),
    update: (id: number, body: CalendarEventUpdate, scope: CalendarEventScope = 'series', occurrenceStart?: string | null) =>
      request<CalendarItem>(`/api/v1/calendar/events/${id}`, {
        method: 'PATCH',
        body,
        query: { scope, occurrence_start: scope === 'occurrence' ? occurrenceStart : undefined }
      }),
    remove: (id: number, scope: CalendarEventScope = 'series', occurrenceStart?: string | null) =>
      request<null>(`/api/v1/calendar/events/${id}`, {
        method: 'DELETE',
        query: { scope, occurrence_start: scope === 'occurrence' ? occurrenceStart : undefined }
      }),
    createHomework: (eventId: number, body: CalendarHomeworkCreate) =>
      request<CalendarHomework>(`/api/v1/calendar/events/${eventId}/homework`, {
        method: 'POST',
        body
      }),
    updateHomework: (homeworkId: number, body: CalendarHomeworkUpdate) =>
      request<CalendarHomework>(`/api/v1/calendar/homework/${homeworkId}`, {
        method: 'PATCH',
        body
      }),
    removeHomework: (homeworkId: number) =>
      request<null>(`/api/v1/calendar/homework/${homeworkId}`, { method: 'DELETE' }),
    uploadHomeworkAttachment: (homeworkId: number, file: File) => {
      const form = new FormData()
      form.append('file', file)
      return request<TutorHomeworkAttachment>(`/api/v1/calendar/homework/${homeworkId}/attachments`, {
        method: 'POST',
        body: form
      })
    },
    deleteHomeworkAttachment: (homeworkId: number, attachmentId: string) =>
      request<null>(`/api/v1/calendar/homework/${homeworkId}/attachments/${attachmentId}`, {
        method: 'DELETE'
      })
  }
}
