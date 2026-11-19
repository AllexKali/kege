// Тесты чистых функций отчёта по номерам заданий.
import { describe, expect, it } from 'vitest'

import { confidenceLabel, deltaClass, formatDelta, masteryCellClass } from '../app/utils/mastery'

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
