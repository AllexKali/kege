import type {
  JournalGradeCell,
  JournalGradeColumn,
  StudentJournal,
  StudentJournalTable,
  StudentReportCreate,
  StudentReportCreated,
  StudentReportListItem,
  StudentPublicReport
} from '~/types/api'

/** API персонального журнала и ссылок для родителя. */
export function useStudentReportsApi() {
  const { request } = useApi()
  return {
    journal: (studentId: string, dateFrom?: string, dateTo?: string) =>
      request<StudentJournal>(`/api/v1/students/${studentId}/journal`, {
        query: { date_from: dateFrom, date_to: dateTo }
      }),
    /** Табличный журнал ученика (личные + групповые занятия, доп. колонки). */
    journalTable: (studentId: string, dateFrom?: string, dateTo?: string) =>
      request<StudentJournalTable>(`/api/v1/students/${studentId}/journal/table`, {
        query: { date_from: dateFrom, date_to: dateTo }
      }),
    /** Общая шкала учителя (источник для журнала). */
    getScale: () =>
      request<{ min_value: number, max_value: number }>('/api/v1/journal/scale'),
    /** Сохранить общую шкалу учителя. */
    saveScale: (minValue: number, maxValue: number) =>
      request<{ min_value: number, max_value: number }>('/api/v1/journal/scale', {
        method: 'PUT',
        body: { min_value: minValue, max_value: maxValue },
        retryPolicy: false
      }),
    /** Compat: шкала в контексте ученика (старый endpoint). */
    scale: (studentId: string, minValue: number, maxValue: number) =>
      request<{ min_value: number, max_value: number }>(`/api/v1/students/${studentId}/journal/scale`, {
        method: 'PUT',
        body: { min_value: minValue, max_value: maxValue },
        retryPolicy: false
      }),
    lesson: (studentId: string, eventId: number, body: {
      occurrence_start: string
      attendance: 'present' | 'absent' | 'late' | 'excused' | 'sick' | 'not_marked'
      grade: number | null
    }) =>
      request<{ id: string, attendance: string, grade: number | null }>(
        `/api/v1/students/${studentId}/journal/lessons/${eventId}`,
        { method: 'PUT', body, retryPolicy: false }
      ),
    createColumn: (body: {
      event_id: number
      occurrence_start: string
      title: string
      sort_order?: number
      min_value?: number | null
      max_value?: number | null
      assignment_id?: number | null
      source_kind?: 'manual' | 'assignment'
    }) =>
      request<JournalGradeColumn>('/api/v1/journal/columns', {
        method: 'POST',
        body,
        retryPolicy: false
      }),
    updateColumn: (columnId: string, body: Partial<{
      title: string
      sort_order: number
      min_value: number | null
      max_value: number | null
      assignment_id: number | null
      source_kind: 'manual' | 'assignment'
    }>) =>
      request<JournalGradeColumn>(`/api/v1/journal/columns/${columnId}`, {
        method: 'PATCH',
        body,
        retryPolicy: false
      }),
    deleteColumn: (columnId: string) =>
      request<{ deleted: boolean }>(`/api/v1/journal/columns/${columnId}`, {
        method: 'DELETE',
        retryPolicy: false
      }),
    upsertManualCell: (columnId: string, studentId: string, value: number | null) =>
      request<JournalGradeCell>(`/api/v1/journal/columns/${columnId}/cells/${studentId}`, {
        method: 'PUT',
        body: { value },
        retryPolicy: false
      }),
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

/** Публичная ссылка на отчёт родителю по токену без авторизации. */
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
