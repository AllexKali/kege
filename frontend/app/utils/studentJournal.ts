import { formatLocalDate } from '~/utils/datetime'

function parseLocalDate(value: string): Date {
  const [year = 0, month = 1, day = 1] = value.split('-').map(Number)
  return new Date(year, month - 1, day)
}

/** Inclusive UI period helpers for the journal. */

/** Журнал группы по умолчанию: с 1-го числа текущего месяца по сегодня (локальные даты). */
export function defaultJournalPeriod(now: Date = new Date()): {
  from: string
  to: string
} {
  return {
    from: formatLocalDate(new Date(now.getFullYear(), now.getMonth(), 1)),
    to: formatLocalDate(now)
  }
}

/** Индивидуальный журнал/отчёт ученика: сегодня включительно и предыдущие 29 дней (30 календарных дат). */
export function defaultStudentJournalPeriod(now: Date = new Date()): {
  from: string
  to: string
} {
  return {
    from: formatLocalDate(new Date(now.getFullYear(), now.getMonth(), now.getDate() - 29)),
    to: formatLocalDate(now)
  }
}

export function previousJournalPeriod(dateFrom: string, dateTo: string): {
  from: string
  to: string
} {
  const from = parseLocalDate(dateFrom)
  const to = parseLocalDate(dateTo)
  const diff = Date.UTC(to.getFullYear(), to.getMonth(), to.getDate())
    - Date.UTC(from.getFullYear(), from.getMonth(), from.getDate())
  const days = Math.max(1, Math.round(diff / 86400000) + 1)
  const previousTo = new Date(from.getFullYear(), from.getMonth(), from.getDate() - 1)
  const previousFrom = new Date(
    previousTo.getFullYear(),
    previousTo.getMonth(),
    previousTo.getDate() - (days - 1)
  )
  return {
    from: formatLocalDate(previousFrom),
    to: formatLocalDate(previousTo)
  }
}

/** Calendar endpoint uses an exclusive end boundary. */
export function calendarEndExclusive(dateTo: string): string {
  const date = parseLocalDate(dateTo)
  return formatLocalDate(new Date(date.getFullYear(), date.getMonth(), date.getDate() + 1))
}
