import type {
  ImportVariantJsonResponse,
  MediaResponse,
  RubricPayload,
  RubricResponse,
  StimulusCreate,
  StimulusResponse,
  TaskCreate,
  TaskFilePreview,
  TaskResponse,
  TaskUpdate,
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

    /** Изменить задание (конструктор: предметные поля, разметка ответа, правила). */
    updateTask: (taskId: string, body: TaskUpdate) =>
      request<TaskResponse>(`/api/v1/tasks/${taskId}`, { method: 'PATCH', body }),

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

    /** Дублировать вариант вместе с заданиями (ТЗ, раздел 8). */
    duplicateVariant: (variantId: number, body?: { title?: string, is_public?: boolean }) =>
      request<VariantResponse>(`/api/v1/tasks/variants/${variantId}/duplicate`, {
        method: 'POST',
        body: body ?? {}
      }),

    /** Дублировать задание внутри варианта (копия добавляется в конец). */
    duplicateTask: (variantId: number, taskId: string) =>
      request<TaskResponse>(`/api/v1/tasks/variants/${variantId}/tasks/${taskId}/duplicate`, {
        method: 'POST'
      }),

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

    /** Получить общее условие по ID. */
    getStimulus: (id: string) =>
      request<StimulusResponse>(`/api/v1/stimuli/${id}`),

    /** Обновить общее условие (автор/администратор). */
    updateStimulus: (id: string, body: Partial<StimulusResponse>) =>
      request<StimulusResponse>(`/api/v1/stimuli/${id}`, { method: 'PATCH', body }),

    /** Загрузить медиафайл в собственное хранилище (возможно, в контексте варианта). */
    uploadMedia: (file: File, variantId?: number) => {
      const form = new FormData()
      form.append('file', file)
      if (variantId != null) {
        form.append('variant_id', String(variantId))
      }
      return request<MediaResponse>('/api/v1/media', { method: 'POST', body: form })
    },

    /** Удалить медиафайл (автор или администратор). */
    deleteMedia: (id: string) =>
      request<null>(`/api/v1/media/${id}`, { method: 'DELETE' }),

    /** Прикрепить загруженный файл к заданию (не встраивая его в текст). */
    uploadTaskFile: (taskId: string, file: File) => {
      const form = new FormData()
      form.append('file', file)
      return request<TaskFilePreview>(`/api/v1/tasks/${taskId}/files`, {
        method: 'POST',
        body: form
      })
    },

    /** Удалить файл задания (внешний или загруженный). */
    deleteTaskFile: (taskId: string, fileId: string) =>
      request<null>(`/api/v1/tasks/${taskId}/files/${fileId}`, { method: 'DELETE' }),

    /** Рубрика задания Части 2 (пустая структура, если ещё не заведена). */
    getRubric: (taskId: string) =>
      request<RubricResponse>(`/api/v1/tasks/${taskId}/rubric`),
    saveRubric: (taskId: string, body: RubricPayload) =>
      request<RubricResponse>(`/api/v1/tasks/${taskId}/rubric`, {
        method: 'PUT',
        body
      }),

    /** Удалить условие (группу). `withTasks` — вместе с заданиями группы. */
    deleteStimulus: (id: string, options: { withTasks?: boolean } = {}) =>
      request<null>(`/api/v1/stimuli/${id}`, {
        method: 'DELETE',
        query: options.withTasks ? { with_tasks: true } : undefined
      })
  }
}
