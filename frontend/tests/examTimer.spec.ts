// Тесты расчёта конца экзамена (`utils/examTimer.ts`).
import { describe, expect, it } from 'vitest'

import {
  DEFAULT_EXAM_DURATION_MINUTES,
  EXAM_DURATION_BY_SUBJECT,
  examEndsAt,
  subjectDurationMinutes
} from '../app/utils/examTimer'

const START = '2026-01-01T09:00:00'

function ms(value: string): number {
  return Date.parse(`${value}Z`)
}

describe('subjectDurationMinutes', () => {
  it('возвращает длительность предмета', () => {
    expect(subjectDurationMinutes('informatics')).toBe(235)
    expect(subjectDurationMinutes('history')).toBe(180)
    expect(subjectDurationMinutes('social_studies')).toBe(210)
  })

  it('для неизвестного предмета берёт значение по умолчанию', () => {
    expect(subjectDurationMinutes('physics')).toBe(DEFAULT_EXAM_DURATION_MINUTES)
    expect(subjectDurationMinutes(null)).toBe(DEFAULT_EXAM_DURATION_MINUTES)
  })

  it('в справочнике нет отрицательных значений', () => {
    for (const value of Object.values(EXAM_DURATION_BY_SUBJECT)) {
      expect(value).toBeGreaterThan(0)
    }
  })
})

describe('examEndsAt', () => {
  it('считает длительность от начала попытки', () => {
    expect(
      examEndsAt({ startedAt: START, durationMinutes: 120 })
    ).toBe(ms('2026-01-01T11:00:00'))
  })

  it('не выходит за жёсткий крайний срок', () => {
    expect(
      examEndsAt({
        startedAt: START,
        durationMinutes: 300,
        deadline: '2026-01-01T12:00:00'
      })
    ).toBe(ms('2026-01-01T12:00:00'))
  })

  it('без длительности использует крайний срок', () => {
    expect(
      examEndsAt({ startedAt: START, deadline: '2026-01-01T13:30:00' })
    ).toBe(ms('2026-01-01T13:30:00'))
  })

  it('без длительности и срока берёт длительность предмета', () => {
    expect(
      examEndsAt({ startedAt: START, subject: 'informatics' })
    ).toBe(ms('2026-01-01T12:55:00'))
    expect(
      examEndsAt({ startedAt: START, subject: 'history' })
    ).toBe(ms('2026-01-01T12:00:00'))
  })

  it('не может посчитать конец без начала попытки', () => {
    expect(examEndsAt({ durationMinutes: 120 })).toBeNull()
    expect(examEndsAt({})).toBeNull()
  })
})
