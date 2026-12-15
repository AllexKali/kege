/**
 * Бэкенд хранит даты как «наивный» UTC (datetime.utcnow(), без таймзоны).
 * Эти помощники переводят такие строки в локальное время и обратно.
 */

function pad(value: number): string {
  return String(value).padStart(2, '0')
}

/** Парсит UTC-строку бэкенда в Date (добавляет 'Z', если таймзоны нет). */
export function parseUtc(value?: string | null): Date | null {
  if (!value) {
    return null
  }
  const normalized = /[zZ]|[+-]\d{2}:\d{2}$/.test(value) ? value : `${value}Z`
  const date = new Date(normalized)
  return Number.isNaN(date.getTime()) ? null : date
}

/** Локальная календарная дата YYYY-MM-DD без UTC-конверсии. */
export function formatLocalDate(date: Date): string {
  if (Number.isNaN(date.getTime())) {
    return ''
  }
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
}

/** Значение для <input type="datetime-local"> из UTC-строки бэкенда. */
export function utcToLocalInput(value?: string | null): string {
  const date = parseUtc(value)
  if (!date) {
    return ''
  }
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
    + `T${pad(date.getHours())}:${pad(date.getMinutes())}`
}

/** Наивная UTC-строка для отправки на бэкенд из локального значения input. */
export function localInputToUtc(value?: string | null): string | null {
  if (!value) {
    return null
  }
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) {
    return null
  }
  return date.toISOString().slice(0, 19)
}

/** Человекочитаемая дата и время в локальной зоне. */
export function formatDateTime(value?: string | null): string {
  const date = parseUtc(value)
  if (!date) {
    return '—'
  }
  return date.toLocaleString('ru-RU', {
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit'
  })
}
