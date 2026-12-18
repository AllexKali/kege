import type {
  AnswerAttachment,
  AttemptDetail,
  AttemptResult,
  AttemptSubmitItem,
  AttemptSummary,
  CheckAnswerResult,
  StartedAttempt
} from '~/types/api'

/**
 * Методы прохождения тестов (backend: /api/v1/attempts).
 *
 * Для start/saveDraft/check/submit повтор по сети включён явно: backend
 * делает их идемпотентными (advisory lock в /start, upsert ответов в
 * /answers и /check, повторная сдача уже завершённой попытки возвращает
 * тот же результат). Это защищает от обрыва соединения на `NS_ERROR_NET_RESET`.
 */
export function useAttemptsApi() {
  const { request } = useApi()

  return {
    /** История попыток текущего пользователя (новые сверху). */
    list: () => request<AttemptSummary[]>('/api/v1/attempts/'),

    /** Начать попытку по назначению. Возвращает задания без правильных ответов. */
    start: (assignmentId: number, registrationBlankNumber?: string | null) => {
      const body: { assignment_id: number, registration_blank_number?: string } = {
        assignment_id: assignmentId
      }
      if (registrationBlankNumber) {
        body.registration_blank_number = registrationBlankNumber
      }
      return request<StartedAttempt>('/api/v1/attempts/start', {
        method: 'POST',
        body,
        retryPolicy: true
      })
    },

    /** Сдать ответы и получить результат автоматической проверки. */
    submit: (attemptId: string, answers: AttemptSubmitItem[]) =>
      request<AttemptResult>(`/api/v1/attempts/${attemptId}/submit`, {
        method: 'POST',
        body: { answers },
        retryPolicy: true
      }),

    /** Режим тренажёра: проверить одно задание и сразу сохранить ответ в статистику. */
    check: (
      attemptId: string,
      taskId: string,
      userAnswer: string,
      extras?: { comment?: string | null, code?: string | null, code_language?: string | null }
    ) =>
      request<CheckAnswerResult>(`/api/v1/attempts/${attemptId}/check`, {
        method: 'POST',
        body: { task_id: taskId, user_answer: userAnswer, ...extras },
        retryPolicy: true
      }),

    /** Подробный разбор попытки (правильные ответы — если разрешено). */
    detail: (attemptId: string) => request<AttemptDetail>(`/api/v1/attempts/${attemptId}`),

    /**
     * Черновик: сохранить ответы без проверки (режим «Проверочная»).
     *
     * Для завершённой попытки с `allow_resubmit_part2` тот же вызов дописывает
     * ответы Части 2 и возвращает `resubmitted: true` (ТЗ, раздел 11).
     */
    saveDraft: (attemptId: string, answers: AttemptSubmitItem[]) =>
      request<{ saved: number, resubmitted?: boolean }>(`/api/v1/attempts/${attemptId}/answers`, {
        method: 'PUT',
        body: { answers },
        retryPolicy: true
      }),

    /** Загрузить файл решения к ответу (docs/student-submissions.md). */
    uploadAttachment: (
      attemptId: string,
      taskId: string,
      file: File,
      options: { kind?: string, caption?: string } = {}
    ) => {
      const body = new FormData()
      body.append('file', file)
      body.append('kind', options.kind ?? 'solution')
      if (options.caption) {
        body.append('caption', options.caption)
      }
      return request<AnswerAttachment>(
        `/api/v1/attempts/${attemptId}/answers/${taskId}/attachments`,
        { method: 'POST', body }
      )
    },

    /** Удалить вложение ответа. */
    deleteAttachment: (attemptId: string, taskId: string, attachmentId: string) =>
      request<unknown>(
        `/api/v1/attempts/${attemptId}/answers/${taskId}/attachments/${attachmentId}`,
        { method: 'DELETE' }
      )
  }
}
