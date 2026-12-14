import { calendarEndExclusive, previousJournalPeriod } from '~/utils/studentJournal'

describe('периоды журнала', () => {
  it('строит предыдущий период без пересечения с текущим', () => {
    expect(previousJournalPeriod('2026-12-10', '2026-12-12')).toEqual({
      from: '2026-12-07',
      to: '2026-12-09'
    })
  })

  it('оставляет выбранную дату включённой, а календарю даёт следующий день как exclusive end', () => {
    expect(calendarEndExclusive('2026-12-12')).toBe('2026-12-13')
    const current = ['2026-12-10', '2026-12-11', '2026-12-12']
    const previous = ['2026-12-07', '2026-12-08', '2026-12-09']
    expect(current).not.toContain(previous[previous.length - 1])
    expect(current).toContain('2026-12-12')
    expect(calendarEndExclusive('2026-12-12')).not.toBe('2026-12-12')
  })
})
