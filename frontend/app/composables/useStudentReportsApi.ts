import type {
  StudentJournal,
  StudentReportCreate,
  StudentReportCreated,
  StudentReportListItem,
  StudentPublicReport
} from '~/types/api'

/** API индивидуального журнала и ссылок для родителя. */
export function useStudentReportsApi() {
  const { request } = useApi()
  return {
    journal: (studentId: string, dateFrom?: string, dateTo?: string) =>
      request<StudentJournal>(`/api/v1/students/${studentId}/journal`, {
        query: { date_from: dateFrom, date_to: dateTo }
      }),
    scale: (studentId: string, minValue: number, maxValue: number) =>
      request<{ min_value: number, max_value: number }>(`/api/v1/students/${studentId}/journal/scale`, {
        method: 'PUT',
        body: { min_value: minValue, max_value: maxValue },
        retryPolicy: false
      }),
    lesson: (studentId: string, eventId: number, body: {
      occurrence_start: string
      attendance: 'present' | 'absent' | 'late' | 'excused'
      grade: number | null
    }) =>
      request<{ id: string, attendance: string, grade: number | null }>(
        `/api/v1/students/${studentId}/journal/lessons/${eventId}`,
        { method: 'PUT', body, retryPolicy: false }
      ),
    message: (studentId: string, content: string) =>
      request<{ content: string, updated_at: string }>(`/api/v1/students/${studentId}/journal/message`, {
        method: 'PUT', body: { content }, retryPolicy: false
      }),
    reports: (studentId: string) =>
      request<StudentReportListItem[]>(`/api/v1/students/${studentId}/reports`),
    createReport: (studentId: string, body: StudentReportCreate) =>
      request<StudentReportCreated>(`/api/v1/students/${studentId}/reports`, {
        method: 'POST', body, retryPolicy: false
      }),
    revokeReport: (studentId: string, reportId: string) =>
      request<{ revoked_at: string }>(`/api/v1/students/${studentId}/reports/${reportId}/revoke`, {
        method: 'POST', retryPolicy: false
      }),
    hideReport: (studentId: string, reportId: string) =>
      request<{ hidden_at: string }>(`/api/v1/students/${studentId}/reports/${reportId}/hide`, {
        method: 'POST', retryPolicy: false
      })
  }
}

/** Публичный запрос намеренно не требует авторизации. */
export function usePublicStudentReportApi() {
  const config = useRuntimeConfig()
  return {
    get: (token: string) =>
      $fetch<StudentPublicReport>(`/api/v1/public/reports/${encodeURIComponent(token)}`, {
        baseURL: config.public.apiBase,
        retry: false
      })
  }
}
