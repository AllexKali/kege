/** Inclusive UI period helpers for the journal. */
export function previousJournalPeriod(dateFrom: string, dateTo: string): {
  from: string
  to: string
} {
  const from = new Date(`${dateFrom}T00:00:00Z`)
  const to = new Date(`${dateTo}T00:00:00Z`)
  const days = Math.max(1, Math.round((to.getTime() - from.getTime()) / 86400000) + 1)
  const previousTo = new Date(from.getTime() - 86400000)
  const previousFrom = new Date(previousTo.getTime() - (days - 1) * 86400000)
  return {
    from: previousFrom.toISOString().slice(0, 10),
    to: previousTo.toISOString().slice(0, 10)
  }
}

/** Calendar endpoint uses an exclusive end boundary. */
export function calendarEndExclusive(dateTo: string): string {
  const date = new Date(`${dateTo}T00:00:00Z`)
  date.setUTCDate(date.getUTCDate() + 1)
  return date.toISOString().slice(0, 10)
}
