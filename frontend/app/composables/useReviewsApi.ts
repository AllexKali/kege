import type {
  ReviewAnnotation,
  ReviewAnnotationPayload,
  ReviewDetail,
  ReviewHistoryResponse,
  ReviewQueueResponse,
  ReviewResult,
  ReviewSavePayload
} from '~/types/api'

/**
 * Проверка Части 2 преподавателем (ТЗ, разделы 10, 14).
 *
 * Очередь и экран проверки, сохранение черновика, завершение/переоткрытие и
 * журнал замечаний. Доступ — только преподаватель/администратор.
 */
export interface ReviewQueueParams {
  group_id?: number
  assignment_id?: number
  test_template_id?: number
  student_id?: string
  task_number?: number
  subject?: string
  only_pending?: boolean
  review_state?: 'active' | 'done' | 'all'
  has_attachments?: boolean
  has_code?: boolean
  has_comment?: boolean
  limit?: number
  offset?: number
}

export function useReviewsApi() {
  const { request } = useApi()

  function queueQuery(params: ReviewQueueParams = {}): string {
    const query = new URLSearchParams()
    if (params.group_id != null) query.set('group_id', String(params.group_id))
    if (params.assignment_id != null) query.set('assignment_id', String(params.assignment_id))
    if (params.test_template_id != null) query.set('test_template_id', String(params.test_template_id))
    if (params.student_id) query.set('student_id', params.student_id)
    if (params.task_number != null && Number.isFinite(params.task_number) && params.task_number > 0) {
      query.set('task_number', String(params.task_number))
    }
    if (params.subject) query.set('subject', params.subject)
    if (params.only_pending != null) query.set('only_pending', String(params.only_pending))
    if (params.review_state) query.set('review_state', params.review_state)
    if (params.has_attachments != null) query.set('has_attachments', String(params.has_attachments))
    if (params.has_code != null) query.set('has_code', String(params.has_code))
    if (params.has_comment != null) query.set('has_comment', String(params.has_comment))
    if (params.limit != null) query.set('limit', String(params.limit))
    if (params.offset != null) query.set('offset', String(params.offset))
    const qs = query.toString()
    return qs ? `?${qs}` : ''
  }

  return {
    /** Очередь проверки: Часть 2 и ответы Части 1 для комментария. */
    queue: (params: ReviewQueueParams = {}) =>
      request<ReviewQueueResponse>(`/api/v1/reviews/queue${queueQuery(params)}`),

    /** Состояние экрана проверки: условие, ответ ученика, рубрика, черновик. */
    get: (answerId: string) => request<ReviewDetail>(`/api/v1/reviews/${answerId}`),
    history: (answerId: string, params: { limit?: number, offset?: number } = {}) => {
      const query = new URLSearchParams()
      if (params.limit != null) query.set('limit', String(params.limit))
      if (params.offset != null) query.set('offset', String(params.offset))
      const suffix = query.toString() ? `?${query.toString()}` : ''
      return request<ReviewHistoryResponse>(`/api/v1/reviews/${answerId}/history${suffix}`)
    },

    /** Сохранить черновик проверки (ID замечаний передаются для upsert). */
    saveDraft: (answerId: string, body: ReviewSavePayload) =>
      request<ReviewResult>(`/api/v1/reviews/${answerId}`, { method: 'PUT', body }),

    /** Завершить проверку и зафиксировать баллы в ответе ученика. */
    complete: (answerId: string, body: ReviewSavePayload) =>
      request<ReviewResult>(`/api/v1/reviews/${answerId}/complete`, { method: 'POST', body }),

    /** Открыть завершённую проверку заново. */
    reopen: (answerId: string, version?: number) =>
      request<ReviewResult>(`/api/v1/reviews/${answerId}/reopen`, {
        method: 'POST',
        ...(version == null ? {} : { body: { version } })
      }),

    /** Добавить замечание в журнал. */
    addAnnotation: (answerId: string, body: ReviewAnnotationPayload) =>
      request<ReviewAnnotation>(`/api/v1/reviews/${answerId}/annotations`, {
        method: 'POST',
        body
      }),

    /** Изменить замечание до завершения проверки. */
    updateAnnotation: (answerId: string, annotationId: string, body: ReviewAnnotationPayload) =>
      request<ReviewAnnotation>(`/api/v1/reviews/${answerId}/annotations/${annotationId}`, {
        method: 'PATCH',
        body
      }),

    /** Удалить замечание до завершения проверки. */
    deleteAnnotation: (answerId: string, annotationId: string, version?: number) =>
      request<{ deleted: boolean }>(`/api/v1/reviews/${answerId}/annotations/${annotationId}${version == null ? '' : `?version=${version}`}`, {
        method: 'DELETE'
      })
  }
}
