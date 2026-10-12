import type {
  DeleteVariantResponse,
  ImportVariantResponse,
  TaskResponse,
  TaskUpdate,
  VariantDetailResponse,
  VariantResponse
} from '~/types/api'

/**
 * Методы работы с вариантами (КИМ) и задачами (backend: /api/v1/tasks).
 */
export function useVariantsApi() {
  const { request } = useApi()

  return {
    /** Список импортированных вариантов с числом заданий. */
    list: () => request<VariantResponse[]>('/api/v1/tasks/variants'),

    /** Полный предпросмотр варианта: задачи, ответы, решения, файлы. */
    get: (id: number) => request<VariantDetailResponse>(`/api/v1/tasks/variants/${id}`),

    /** Импорт варианта с kompege.ru по номеру КИМ (может занимать время). */
    import: (kimNumber: number, title?: string) =>
      request<ImportVariantResponse>(`/api/v1/tasks/import/${kimNumber}`, {
        method: 'POST',
        query: title ? { title } : undefined
      }),

    /** Переименование варианта. */
    rename: (id: number, title: string) =>
      request<VariantResponse>(`/api/v1/tasks/variants/${id}`, {
        method: 'PATCH',
        body: { title }
      }),

    /** Удаление варианта. `force` позволяет стереть историю попыток (ответ 409 без него). */
    remove: (id: number, force = false) =>
      request<DeleteVariantResponse>(`/api/v1/tasks/variants/${id}`, {
        method: 'DELETE',
        query: force ? { force: true } : undefined
      }),

    /** Правка задачи: ключ, текст, комментарий, решение, скрытие. */
    updateTask: (taskId: string, body: TaskUpdate) =>
      request<TaskResponse>(`/api/v1/tasks/${taskId}`, { method: 'PATCH', body })
  }
}
