import type {
  ImportVariantJsonResponse,
  StimulusCreate,
  StimulusResponse,
  TaskCreate,
  TaskResponse,
  VariantCreate,
  VariantResponse
} from '~/types/api'

/**
 * Конструктор вариантов и медиа (Этап 2, backend: /api/v1/tasks, /api/v1/stimuli).
 *
 * Покрывает ручное создание варианта и заданий, перестановку/удаление,
 * JSON-обмен (`kege-variant/1`) и общие условия (stimuli).
 */
export function useConstructorApi() {
  const { request } = useApi()

  return {
    /** Создать вариант вручную. `subject` — код предмета (доступные учителю). */
    createVariant: (body: VariantCreate) =>
      request<VariantResponse>('/api/v1/tasks/variants', { method: 'POST', body }),

    /** Добавить задание в вариант (или переиспользовать существующее через `task_id`). */
    addTask: (variantId: number, body: TaskCreate) =>
      request<TaskResponse>(`/api/v1/tasks/variants/${variantId}/tasks`, { method: 'POST', body }),

    /** Убрать задание из варианта. */
    removeTask: (variantId: number, taskId: string) =>
      request<null>(`/api/v1/tasks/variants/${variantId}/tasks/${taskId}`, { method: 'DELETE' }),

    /** Задать порядок заданий в варианте (сверху вниз). */
    reorder: (variantId: number, order: string[]) =>
      request<VariantResponse>(`/api/v1/tasks/variants/${variantId}/reorder`, {
        method: 'POST',
        body: { order }
      }),

    /** Выгрузить вариант в формате `kege-variant/1`. */
    exportVariant: (variantId: number) =>
      request<Record<string, unknown>>(`/api/v1/tasks/variants/${variantId}/export`),

    /** Импортировать вариант из документа `kege-variant/1`. */
    importVariant: (document: Record<string, unknown>, subject?: string) =>
      request<ImportVariantJsonResponse>('/api/v1/tasks/variants/import-json', {
        method: 'POST',
        body: document,
        query: subject ? { subject } : undefined
      }),

    /** Создать общее условие (stimulus). */
    createStimulus: (body: StimulusCreate) =>
      request<StimulusResponse>('/api/v1/stimuli', { method: 'POST', body }),

    /** Список условий по предмету. */
    listStimuli: (subject?: string) =>
      request<StimulusResponse[]>('/api/v1/stimuli', { query: subject ? { subject } : undefined }),

    /** Удалить условие. */
    deleteStimulus: (id: string) =>
      request<null>(`/api/v1/stimuli/${id}`, { method: 'DELETE' })
  }
}
