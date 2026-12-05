// Тесты чистых функций отчёта по номерам заданий.
import { describe, expect, it } from 'vitest'

import {
  confidenceLabel,
  deltaClass,
  formatDelta,
  masteryCellClass,
  statusShares,
  summarizeMastery
} from '../app/utils/mastery'

describe('formatDelta', () => {
  it('показывает знак и процентные пункты', () => {
    expect(formatDelta(4.25)).toBe('+4,3 п.п.')
    expect(formatDelta(-31)).toBe('−31 п.п.')
    expect(formatDelta(0)).toBe('0 п.п.')
  })

  it('пустые значения не превращаются в ноль', () => {
    expect(formatDelta(null)).toBe('—')
    expect(formatDelta(undefined)).toBe('—')
    expect(formatDelta(Number.NaN)).toBe('—')
  })
})

describe('confidenceLabel', () => {
  it('малое число данных помечено явно', () => {
    expect(confidenceLabel('low')).toBe('Мало данных')
    expect(confidenceLabel('medium')).toBe('Средняя')
    expect(confidenceLabel('high')).toBe('Высокая')
  })
})

describe('цвета', () => {
  it('слабые номера красные, сильные — зелёные', () => {
    expect(masteryCellClass(25)).toContain('red')
    expect(masteryCellClass(50)).toContain('amber')
    expect(masteryCellClass(75)).toContain('emerald')
    expect(masteryCellClass(null)).toContain('slate')
  })

  it('отставание от предмета выделяется', () => {
    expect(deltaClass(-15)).toContain('red')
    expect(deltaClass(-5)).toContain('amber')
    expect(deltaClass(12)).toContain('emerald')
    expect(deltaClass(null)).toContain('slate')
  })
})

describe('summarizeMastery', () => {
  it('суммирует решения и усредняет mastery по видимым номерам', () => {
    expect(summarizeMastery([
      { samples: 10, pending: 2, mastery_percent: 40 },
      { samples: 30, pending: 0, mastery_percent: 60 }
    ])).toEqual({ answers: 40, pending: 2, mastery: 50 })
  })

  it('пустой набор не делит на ноль', () => {
    expect(summarizeMastery([])).toEqual({ answers: 0, pending: 0, mastery: null })
  })
})

describe('statusShares', () => {
  it('считает доли статусов в процентах, включая ответы на проверке', () => {
    expect(statusShares([
      { correct: 2, partial: 1, incorrect: 1, pending: 0 },
      { correct: 0, partial: 0, incorrect: 0, pending: 4 }
    ])).toEqual({ correct: 25, partial: 12.5, incorrect: 12.5, pending: 50 })
  })

  it('пустой набор даёт нули', () => {
    expect(statusShares([])).toEqual({ correct: 0, partial: 0, incorrect: 0, pending: 0 })
  })
})
