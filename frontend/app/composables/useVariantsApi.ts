import type {
  DeleteVariantResponse,
  ImportVariantResponse,
  SubmissionConfigInput,
  TaskResponse,
  TaskUpdate,
  VariantDetailResponse,
  VariantResponse,
  VariantScope
} from '~/types/api'

/**
 * Методы работы с вариантами (КИМ) и задачами (backend: /api/v1/tasks).
 */
export function useVariantsApi() {
  const { request } = useApi()

  return {
    /**
     * Список доступных вариантов с числом заданий.
     * `scope` — 'shared' (общие) или 'personal' (личные); без него — все доступные.
     * `subject` — фильтр по коду предмета (Этап 1).
     */
    list: (scope?: VariantScope, subject?: string) =>
      request<VariantResponse[]>('/api/v1/tasks/variants', {
        query: {
          ...(scope ? { scope } : {}),
          ...(subject ? { subject } : {})
        }
      }),

    /** Полный предпросмотр варианта: задачи, ответы, решения, файлы. */
    get: (id: number) => request<VariantDetailResponse>(`/api/v1/tasks/variants/${id}`),

    /**
     * Импорт варианта с kompege.ru по номеру КИМ (может занимать время).
     * `isPublic` — сделать вариант общим (виден всем учителям); по умолчанию личный.
     */
    import: (kimNumber: number, title?: string, isPublic?: boolean, refresh?: boolean) =>
      request<ImportVariantResponse>(`/api/v1/tasks/import/${kimNumber}`, {
        method: 'POST',
        query: {
          ...(title ? { title } : {}),
          ...(isPublic !== undefined ? { is_public: isPublic } : {}),
          ...(refresh ? { refresh: true } : {})
        }
      }),

    /** Переименование варианта. */
    rename: (id: number, title: string) =>
      request<VariantResponse>(`/api/v1/tasks/variants/${id}`, {
        method: 'PATCH',
        body: { title }
      }),

    /** Смена доступа варианта: общий (виден всем учителям) или личный (только автор). */
    setVisibility: (id: number, isPublic: boolean) =>
      request<VariantResponse>(`/api/v1/tasks/variants/${id}`, {
        method: 'PATCH',
        body: { is_public: isPublic }
      }),

    /**
     * Настройки дополнительных каналов сдачи по умолчанию.
     * `null` очищает настройки — задания без своего конфига их не наследуют.
     */
    setSubmissionConfig: (id: number, config: SubmissionConfigInput | null) =>
      request<VariantResponse>(`/api/v1/tasks/variants/${id}`, {
        method: 'PATCH',
        body: { submission_config: config }
      }),

    /** Опубликовать вариант после заполнения ответов (черновик назначать нельзя). */
    publish: (id: number) =>
      request<VariantResponse>(`/api/v1/tasks/variants/${id}/publish`, {
        method: 'POST'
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
