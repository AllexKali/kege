// Тесты утилиты расчёта дедлайна таймера (`utils/examTimer.ts`).
import { describe, expect, it } from 'vitest'

import { examEndsAt } from '../app/utils/examTimer'

const START = '2026-01-01T09:00:00'

function ms(value: string): number {
  return Date.parse(`${value}Z`)
}

describe('examEndsAt', () => {
  it('считает длительность от начала попытки', () => {
    expect(
      examEndsAt({ startedAt: START, durationMinutes: 120 })
    ).toBe(ms('2026-01-01T11:00:00'))
  })

  it('не считает по умолчанию после начала', () => {
    expect(
      examEndsAt({
        startedAt: START,
        durationMinutes: 300,
        deadline: '2026-01-01T12:00:00'
      })
    ).toBe(ms('2026-01-01T12:00:00'))
  })

  it('без длительности возвращает только дедлайн', () => {
    expect(
      examEndsAt({ startedAt: START, deadline: '2026-01-01T13:30:00' })
    ).toBe(ms('2026-01-01T13:30:00'))
  })

  it('при дедлайне и длительности возвращает более ранний', () => {
    expect(examEndsAt({ startedAt: START, subject: 'informatics' })).toBeNull()
    expect(examEndsAt({ startedAt: START, subject: 'history' })).toBeNull()
    expect(examEndsAt({ startedAt: START })).toBeNull()
  })

  it('без явных настроек даже при начале попытки и предмете возвращает null', () => {
    expect(examEndsAt({ durationMinutes: 120 })).toBeNull()
    expect(examEndsAt({})).toBeNull()
  })

  it('возвращает только дедлайн если задан только дедлайн', () => {
    expect(examEndsAt({ deadline: '2026-01-01T13:30:00' })).toBe(ms('2026-01-01T13:30:00'))
  })
})
