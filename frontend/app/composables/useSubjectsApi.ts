import type { Subject, SubjectCreate, SubjectProfile, UserSubjectsResponse } from '~/types/api'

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

    /** Создать новый предмет (только администратор). */
    create: (body: SubjectCreate) =>
      request<SubjectProfile>('/api/v1/subjects', { method: 'POST', body }),

    /** Переопределить максимум баллов за номер задания (только администратор). */
    setTaskMax: (code: string, examNumber: number, maxScore: number) =>
      request<SubjectProfile>(`/api/v1/subjects/${code}/tasks/${examNumber}`, {
        method: 'PUT',
        body: { max_score: maxScore }
      }),

    /** Сбросить максимум номера к значению профиля (только администратор). */
    resetTaskMax: (code: string, examNumber: number) =>
      request<SubjectProfile>(`/api/v1/subjects/${code}/tasks/${examNumber}`, {
        method: 'DELETE'
      }),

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
