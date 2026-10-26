import type {
  AssignmentBulkCreate,
  AssignmentBulkResponse,
  AssignmentCreate,
  AssignmentResponse,
  AssignmentUpdate,
  MessageResponse
} from '~/types/api'

/**
 * Методы работы с назначениями (backend: /api/v1/assignments).
 */
export function useAssignmentsApi() {
  const { request } = useApi()

  return {
    /** Учитель — созданные им назначения; ученик — назначенные ему и его группам. */
    list: () => request<AssignmentResponse[]>('/api/v1/assignments/'),

    /** Карточка одного назначения. */
    get: (id: number) => request<AssignmentResponse>(`/api/v1/assignments/${id}`),

    /** Назначить вариант группе или ученику (ровно одна цель). */
    create: (body: AssignmentCreate) =>
      request<AssignmentResponse>('/api/v1/assignments/', { method: 'POST', body }),

    /** Назначить вариант сразу нескольким группам и/или ученикам. */
    createBulk: (body: AssignmentBulkCreate) =>
      request<AssignmentBulkResponse>('/api/v1/assignments/bulk', { method: 'POST', body }),

    /** Изменить настройки: доступен с, время окончания, лимит попыток, показ ответов. */
    update: (id: number, body: AssignmentUpdate) =>
      request<AssignmentResponse>(`/api/v1/assignments/${id}`, { method: 'PATCH', body }),

    /** Отменить назначение. */
    remove: (id: number) =>
      request<MessageResponse & { assignment_id: number }>(`/api/v1/assignments/${id}`, {
        method: 'DELETE'
      })
  }
}
