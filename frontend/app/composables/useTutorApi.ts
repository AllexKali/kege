import type {
  TutorAttendanceBulkUpdate,
  TutorAttendanceRecord,
  TutorAttendanceResponse,
  TutorBalance,
  TutorGroupOverviewResponse,
  TutorHomework,
  TutorHomeworkAttachment,
  TutorHomeworkCreate,
  TutorHomeworkFilters,
  TutorHomeworkUpdate,
  TutorLesson,
  TutorLessonCreate,
  TutorLessonUpdate,
  TutorLessonsFilters,
  TutorPackage,
  TutorPackageCreate,
  TutorPackageUpdate,
  TutorPayment,
  TutorPaymentCreate,
  TutorPaymentUpdate,
  TutorPaymentsFilters,
  TutorSettingsResponse,
  TutorSettingsUpdate,
  TutorStudentOverviewResponse,
  TutorTargetKind
} from '~/types/api'

import {
  tutorBalanceFrom,
  tutorHomeworkQuery,
  tutorLessonsQuery,
  tutorPaymentsQuery
} from '~/utils/tutor'

/** Методы клиента для кабинета репетитора (/api/v1/tutor). */
export function useTutorApi() {
  const { request } = useApi()

  return {
    settings: () => request<TutorSettingsResponse>('/api/v1/tutor/settings'),
    updateSettings: (body: TutorSettingsUpdate) =>
      request<TutorSettingsResponse>('/api/v1/tutor/settings', { method: 'PATCH', body }),

    packages: (includeInactive = true) =>
      request<TutorPackage[]>('/api/v1/tutor/packages', { query: { include_inactive: includeInactive } }),
    createPackage: (body: TutorPackageCreate) =>
      request<TutorPackage>('/api/v1/tutor/packages', { method: 'POST', body }),
    updatePackage: (id: string, body: TutorPackageUpdate) =>
      request<TutorPackage>(`/api/v1/tutor/packages/${id}`, { method: 'PATCH', body }),
    deletePackage: (id: string) =>
      request<null>(`/api/v1/tutor/packages/${id}`, { method: 'DELETE' }),

    payments: (filters: TutorPaymentsFilters) =>
      request<TutorPayment[]>('/api/v1/tutor/payments', { query: tutorPaymentsQuery(filters) }),
    createPayment: (body: TutorPaymentCreate) =>
      request<TutorPayment>('/api/v1/tutor/payments', { method: 'POST', body }),
    updatePayment: (id: string, body: TutorPaymentUpdate) =>
      request<TutorPayment>(`/api/v1/tutor/payments/${id}`, { method: 'PATCH', body }),
    deletePayment: (id: string) =>
      request<null>(`/api/v1/tutor/payments/${id}`, { method: 'DELETE' }),

    lessons: (filters: TutorLessonsFilters) =>
      request<TutorLesson[]>('/api/v1/tutor/lessons', { query: tutorLessonsQuery(filters) }),
    createLesson: (body: TutorLessonCreate) =>
      request<TutorLesson>('/api/v1/tutor/lessons', { method: 'POST', body }),
    updateLesson: (id: string, body: TutorLessonUpdate, options?: { occurrence_start?: string | null, scope?: 'series' | 'occurrence' }) =>
      request<TutorLesson>(`/api/v1/tutor/lessons/${id}`, {
        method: 'PATCH',
        body,
        query: {
          occurrence_start: options?.scope === 'occurrence' ? (options.occurrence_start ?? undefined) : undefined,
          scope: options?.scope
        }
      }),
    deleteLesson: (id: string, options?: { occurrence_start?: string | null, scope?: 'series' | 'occurrence' }) =>
      request<null>(`/api/v1/tutor/lessons/${id}`, {
        method: 'DELETE',
        query: {
          occurrence_start: options?.scope === 'occurrence' ? (options.occurrence_start ?? undefined) : undefined,
          scope: options?.scope
        }
      }),
    attendance: (lessonId: string, options?: { occurrence_start?: string | null }) =>
      request<TutorAttendanceRecord[] | TutorAttendanceResponse>(`/api/v1/tutor/lessons/${lessonId}/attendance`, {
        query: { occurrence_start: options?.occurrence_start ?? undefined }
      }),
    updateAttendance: (lessonId: string, body: TutorAttendanceBulkUpdate, options?: { occurrence_start?: string | null }) =>
      request<TutorAttendanceRecord[] | TutorAttendanceResponse>(`/api/v1/tutor/lessons/${lessonId}/attendance`, {
        method: 'PUT',
        body,
        query: { occurrence_start: options?.occurrence_start ?? undefined }
      }),

    homework: (filters: TutorHomeworkFilters) =>
      request<TutorHomework[]>('/api/v1/tutor/homework', { query: tutorHomeworkQuery(filters) }),
    createHomework: (body: TutorHomeworkCreate) =>
      request<TutorHomework>('/api/v1/tutor/homework', { method: 'POST', body }),
    updateHomework: (id: string, body: TutorHomeworkUpdate) =>
      request<TutorHomework>(`/api/v1/tutor/homework/${id}`, { method: 'PATCH', body }),
    deleteHomework: (id: string) =>
      request<null>(`/api/v1/tutor/homework/${id}`, { method: 'DELETE' }),
    assignments: (filters: { student_id?: string, group_id?: number }) =>
      request<Array<{ id: number, variant_title?: string | null, title?: string | null, group_id?: number | null, student_id?: string | null }>>(
        '/api/v1/tutor/assignments',
        { query: { student_id: filters.student_id, group_id: filters.group_id } }
      ),
    uploadHomeworkAttachment: (homeworkId: string, file: File) => {
      const form = new FormData()
      form.append('file', file)
      return request<TutorHomeworkAttachment>(`/api/v1/tutor/homework/${homeworkId}/attachments`, {
        method: 'POST',
        body: form
      })
    },
    deleteHomeworkAttachment: (homeworkId: string, attachmentId: string) =>
      request<null>(`/api/v1/tutor/homework/${homeworkId}/attachments/${attachmentId}`, {
        method: 'DELETE'
      }),

    studentBalance: (studentId: string) =>
      request<TutorBalance>(`/api/v1/tutor/balances/students/${studentId}`),
    groupBalance: (groupId: number) =>
      request<TutorBalance>(`/api/v1/tutor/balances/groups/${groupId}`),
    studentOverview: (studentId: string) =>
      request<TutorStudentOverviewResponse>(`/api/v1/tutor/students/${studentId}/overview`),
    groupOverview: (groupId: number) =>
      request<TutorGroupOverviewResponse>(`/api/v1/tutor/groups/${groupId}/overview`)
  }
}

/** Ответ attendance может быть массивом или объектом с items. */
export function tutorAttendanceItems(
  payload?: TutorAttendanceRecord[] | TutorAttendanceResponse | null
): TutorAttendanceRecord[] {
  if (Array.isArray(payload)) {
    return payload
  }
  return payload?.items ?? []
}

/**
 * Кэш остатков целей для списков занятий/оплат/ДЗ. Баланс всегда пересчитывается
 * бэкендом, кэш живёт только в рамках загрузки списка и обновляется после правок.
 */
export function useTutorBalances() {
  const api = useTutorApi()
  const students = ref<Record<string, TutorBalance>>({})
  const groups = ref<Record<string, TutorBalance>>({})

  function targetKey(kind: TutorTargetKind, id: string | number): string {
    return `${kind === 'student' ? 'student' : 'group'}:${id}`
  }

  function get(kind: TutorTargetKind, id: string | number | null | undefined): TutorBalance | null {
    if (id == null || id === '') {
      return null
    }
    const key = targetKey(kind, id)
    if (kind === 'student') {
      return students.value[key] ?? null
    }
    return groups.value[key] ?? null
  }

  function set(kind: TutorTargetKind, id: string | number, balance: TutorBalance) {
    const key = targetKey(kind, id)
    const value = tutorBalanceFrom(balance)
    if (kind === 'student') {
      students.value[key] = value
    } else {
      groups.value[key] = value
    }
  }

  async function refresh(kind: TutorTargetKind, id: string | number) {
    try {
      const balance = kind === 'student'
        ? await api.studentBalance(String(id))
        : await api.groupBalance(Number(id))
      set(kind, id, balance)
    } catch {
      // Отсутствующий остаток не должен блокировать список: покажем «—».
    }
  }

  async function loadTargets(studentIds: string[], groupIds: number[]) {
    const uniqueStudents = [...new Set(studentIds.filter(Boolean))].slice(0, 40)
    const uniqueGroups = [...new Set(groupIds.filter(id => Number.isFinite(id) && id > 0))].slice(0, 40)
    await Promise.all([
      ...uniqueStudents.map(id => refresh('student', id)),
      ...uniqueGroups.map(id => refresh('group', id))
    ])
  }

  return { students, groups, get, set, refresh, loadTargets }
}
