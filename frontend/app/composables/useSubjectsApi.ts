import type { Subject, SubjectProfile, UserSubjectsResponse } from '~/types/api'

/**
 * Справочник предметов и назначение предметов учителям (Этап 1).
 *
 * Backend: `/api/v1/subjects`, `/api/v1/users/{id}/subjects`.
 */
export function useSubjectsApi() {
  const { request } = useApi()

  return {
    /** Предметы, доступные текущему пользователю (учителю — назначенные). */
    list: () => request<Subject[]>('/api/v1/subjects'),

    /** Профиль предмета (номера заданий, части, баллы, типы ответа) — конструктор. */
    profile: (code: string) =>
      request<SubjectProfile>(`/api/v1/subjects/${code}/profile`),

    /** Предметы учителя (только администратор). */
    teacherSubjects: (userId: string) =>
      request<UserSubjectsResponse>(`/api/v1/users/${userId}/subjects`),

    /** Полная замена набора предметов учителя (только администратор). */
    setTeacherSubjects: (userId: string, subjects: string[]) =>
      request<UserSubjectsResponse>(`/api/v1/users/${userId}/subjects`, {
        method: 'PUT',
        body: { subjects }
      })
  }
}
