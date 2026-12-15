import type { GroupDetailResponse, GroupJournal, GroupResponse, MessageResponse } from '~/types/api'

/**
 * Методы работы с учебными группами (backend: /api/v1/groups).
 */
export function useGroupsApi() {
  const { request } = useApi()

  return {
    /** Список групп: для учителя — созданные им, для ученика — в которых состоит. */
    list: () => request<GroupResponse[]>('/api/v1/groups/'),

    /** Группа вместе со списком учеников. */
    get: (id: number) => request<GroupDetailResponse>(`/api/v1/groups/${id}`),

    /** Журнал группы за период: ученики, занятия и отметки. */
    journal: (id: number, dateFrom?: string, dateTo?: string) =>
      request<GroupJournal>(`/api/v1/groups/${id}/journal`, {
        query: { date_from: dateFrom, date_to: dateTo }
      }),

    create: (name: string) =>
      request<GroupResponse>('/api/v1/groups/', { method: 'POST', body: { name } }),

    rename: (id: number, name: string) =>
      request<GroupResponse>(`/api/v1/groups/${id}`, { method: 'PATCH', body: { name } }),

    remove: (id: number) =>
      request<MessageResponse>(`/api/v1/groups/${id}`, { method: 'DELETE' }),

    /** Вступить в группу по инвайт-коду (ученик). */
    join: (invite_code: string) =>
      request<MessageResponse>('/api/v1/groups/join', { method: 'POST', body: { invite_code } }),

    /** Добавить ученика по логину или ID (учитель). */
    addStudent: (id: number, body: { username?: string, student_id?: string }) =>
      request<MessageResponse>(`/api/v1/groups/${id}/students`, { method: 'POST', body }),

    /** Исключить ученика из группы (учитель). */
    removeStudent: (id: number, studentId: string) =>
      request<MessageResponse>(`/api/v1/groups/${id}/students/${studentId}`, { method: 'DELETE' })
  }
}
