import type {
  FipiImportRequest,
  FipiImportResponse,
  FipiOptionsResponse,
  KompegeTaskImportRequest,
  KompegeTaskImportResponse,
  KnowledgeBulkAddResponse,
  KnowledgeTask,
  KnowledgeTaskCreate,
  VariantFromTasksCreate,
  VariantResponse
} from '~/types/api'

/**
 * База знаний заданий (ТЗ, раздел 8, backend: /api/v1/knowledge).
 *
 * Задания хранятся по предметам и не привязаны к варианту: их можно создавать,
 * править и удалять независимо, а затем собирать из них варианты. Задание,
 * созданное внутри варианта, тоже попадает в базу знаний (общая таблица tasks).
 */
export function useKnowledgeApi() {
  const { request } = useApi()

  return {
    /** Задания базы знаний по предметам учителя (с фильтрами). */
    listTasks: (params: {
      subject?: string
      exam_number?: number
      is_draft?: boolean
      stimulus_id?: string
      search?: string
      unassigned?: boolean
      limit?: number
      offset?: number
    } = {}) =>
      request<KnowledgeTask[]>('/api/v1/knowledge/tasks', { query: params }),

    /** Карточка задания базы знаний. */
    getTask: (taskId: string) =>
      request<KnowledgeTask>(`/api/v1/knowledge/tasks/${taskId}`),

    /** Создать задание без привязки к варианту. */
    createTask: (body: KnowledgeTaskCreate) =>
      request<KnowledgeTask>('/api/v1/knowledge/tasks', { method: 'POST', body }),

    /** Удалить задание из базы знаний (запрещено, если есть ответы учеников). */
    deleteTask: (taskId: string) =>
      request<null>(`/api/v1/knowledge/tasks/${taskId}`, { method: 'DELETE' }),

    /** Обновить задание в базе знаний. */
    updateTask: (taskId: string, body: Partial<KnowledgeTaskCreate> & { stimulus_id?: string | null }) =>
      request<KnowledgeTask>(`/api/v1/knowledge/tasks/${taskId}`, { method: 'PATCH', body }),

    /** Создать вариант из выбранных заданий (сортирует по номеру). */
    createVariantFromTasks: (body: VariantFromTasksCreate) =>
      request<VariantResponse>('/api/v1/knowledge/variants/from-tasks', {
        method: 'POST',
        body
      }),

    /** Добавить выбранные задания в существующий вариант. */
    addTasksToVariant: (variantId: number, taskIds: string[]) =>
      request<KnowledgeBulkAddResponse>(
        `/api/v1/knowledge/variants/${variantId}/tasks/bulk`,
        { method: 'POST', body: { task_ids: taskIds } }
      ),

    /** Предметы и типы заданий, доступные для импорта с ege.fipi.ru. */
    fipiOptions: () => request<FipiOptionsResponse>('/api/v1/knowledge/fipi/options'),

    /**
     * Импорт подборки напрямую из открытого банка ФИПИ в базу знаний.
     * Сервер сам скачивает задания, поэтому запрос может занять несколько секунд.
     */
    importFipi: (body: FipiImportRequest) =>
      request<FipiImportResponse>('/api/v1/knowledge/fipi/import', {
        method: 'POST',
        body,
        retryPolicy: false
      }),

    importKompegeTask: (body: KompegeTaskImportRequest) =>
      request<KompegeTaskImportResponse>('/api/v1/knowledge/kompege-task/import', {
        method: 'POST',
        body,
        retryPolicy: false
      })
  }
}
