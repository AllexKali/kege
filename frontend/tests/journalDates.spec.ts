import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

import { formatDateTime, parseUtc } from '~/utils/datetime'
import { defaultJournalPeriod, defaultStudentJournalPeriod, previousJournalPeriod } from '~/utils/studentJournal'

function countDates(from: string, to: string): number {
  const [fy, fm, fd] = from.split('-').map(Number)
  const [ty, tm, td] = to.split('-').map(Number)
  return Math.round((Date.UTC(ty!, tm! - 1, td!) - Date.UTC(fy!, fm! - 1, fd!)) / 86400000) + 1
}

describe('даты журнала группы и ученика', () => {
  const originalTz = process.env.TZ

  beforeAll(() => {
    process.env.TZ = 'Europe/Moscow'
  })

  afterAll(() => {
    if (originalTz === undefined) delete process.env.TZ
    else process.env.TZ = originalTz
  })

  it('строит локальные границы периода группы (текущий месяц) в UTC+3 без сдвига на предыдущий день', () => {
    // 00:30 1 января по Москве; локальная дата уже новый год, хотя UTC ещё 31 декабря.
    const now = new Date('2026-12-31T21:30:00Z')
    expect(defaultJournalPeriod(now)).toEqual({
      from: '2027-01-01',
      to: '2027-01-01'
    })
  })

  it('не превращает первый день месяца в последний день предыдущего в UTC+3', () => {
    const now = new Date('2026-12-14T21:05:00Z')
    expect(defaultJournalPeriod(now)).toEqual({
      from: '2026-12-01',
      to: '2026-12-15'
    })
  })

  it('строит для ученика последние 30 календарных дат включительно в UTC+3', () => {
    // 00:05 15 декабря по Москве, в UTC ещё 14 декабря.
    const now = new Date('2026-12-14T21:05:00Z')
    const period = defaultStudentJournalPeriod(now)
    expect(period).toEqual({
      from: '2026-11-16',
      to: '2026-12-15'
    })
    expect(countDates(period.from, period.to)).toBe(30)

    // 00:30 1 января по Москве: сегодня 2027-01-01, а не 2026-12-31.
    const newYear = defaultStudentJournalPeriod(new Date('2026-12-31T21:30:00Z'))
    expect(newYear).toEqual({
      from: '2026-12-03',
      to: '2027-01-01'
    })
    expect(countDates(newYear.from, newYear.to)).toBe(30)
  })

  it('предыдущий период ученика — ровно 30 дней до текущего без пересечения', () => {
    const current = defaultStudentJournalPeriod(new Date('2026-12-14T21:05:00Z'))
    const previous = previousJournalPeriod(current.from, current.to)
    expect(previous).toEqual({
      from: '2026-10-17',
      to: '2026-11-15'
    })
    expect(countDates(previous.from, previous.to)).toBe(30)
    expect(previous.to < current.from).toBe(true)
  })

  it('трактует naive-UTC occurrence_start как UTC и показывает локальное время', () => {
    const value = '2026-12-15T09:00:00'
    expect(parseUtc(value)?.toISOString()).toBe('2026-12-15T09:00:00.000Z')
    expect(formatDateTime(value)).toBe('15.12.2026, 12:00')
  })

  it('журнал группы использует помощник текущего месяца', () => {
    const source = readFileSync(resolve(process.cwd(), 'app/pages/dashboard/journal.vue'), 'utf8')
    expect(source).toContain('formatDateTime(lesson.occurrence_start)')
    expect(source).toContain('defaultJournalPeriod()')
    expect(source).not.toContain('defaultStudentJournalPeriod')
    expect(source).not.toContain('new Date(value)')
    expect(source).not.toContain('toISOString().slice(0, 10)')
  })

  it('карточка ученика берёт последние 30 дней из локального помощника, а не из UTC', () => {
    const source = readFileSync(resolve(process.cwd(), 'app/pages/dashboard/students/[id].vue'), 'utf8')
    expect(source).toContain('defaultStudentJournalPeriod()')
    expect(source).not.toContain('defaultJournalPeriod()')
    expect(source).not.toContain('toISOString().slice(0, 10)')
  })

  it('публичный отчёт парсит date-only дату локально без сдвига дня', () => {
    const source = readFileSync(resolve(process.cwd(), 'app/pages/report/[token].vue'), 'utf8')
    expect(source).toContain('`${value}T00:00:00`')
    expect(source).not.toContain('new Date(value)')
  })
})
