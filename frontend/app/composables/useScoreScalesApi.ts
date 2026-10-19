import type { ScoreScale, ScoreScaleConvert, ScoreScaleRow } from '~/types/api'

/**
 * Шкала перевода первичного балла в тестовый (backend: `/api/v1/score-scales`).
 *
 * Учитель настраивает шкалы только по своим предметам, администратор — по любым.
 * Шкала задаётся целиком на пару (предмет, год): `replace` полностью заменяет
 * прежний набор строк.
 */
export function useScoreScalesApi() {
  const { request } = useApi()

  return {
    /** Список шкал (учитель — по своим предметам, админ — по всем). */
    list: (subject?: string, year?: number) =>
      request<ScoreScale[]>('/api/v1/score-scales', {
        query: {
          ...(subject ? { subject } : {}),
          ...(year != null ? { year } : {})
        }
      }),

    /** Полная замена шкалы для (предмет, год). */
    replace: (subject: string, year: number, rows: ScoreScaleRow[]) =>
      request<ScoreScale>('/api/v1/score-scales', {
        method: 'PUT',
        body: { subject, year, rows }
      }),

    /** Перевод одного первичного балла в тестовый (null, если шкала не задана). */
    convert: (subject: string, year: number, primaryScore: number) =>
      request<ScoreScaleConvert>('/api/v1/score-scales/convert', {
        query: { subject, year, primary_score: primaryScore }
      })
  }
}
