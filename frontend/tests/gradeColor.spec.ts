import { describe, expect, it } from 'vitest'
import { gradeColor } from '../app/utils/gradeColor'

describe('gradeColor', () => {
  it('красный на минимуме, жёлтый в середине, зелёный на максимуме', () => {
    expect(gradeColor(1, 1, 5)).toBe('#ef4444')
    expect(gradeColor(3, 1, 5)).toBe('#eab308')
    expect(gradeColor(5, 1, 5)).toBe('#22c55e')
  })

  it('промежуточные значения — плавный градиент', () => {
    const lowMid = gradeColor(2, 1, 5)!
    const highMid = gradeColor(4, 1, 5)!
    expect(lowMid).not.toBe('#ef4444')
    expect(lowMid).not.toBe('#eab308')
    expect(highMid).not.toBe('#eab308')
    expect(highMid).not.toBe('#22c55e')
  })

  it('работает для произвольной шкалы', () => {
    expect(gradeColor(0, 0, 100)).toBe('#ef4444')
    expect(gradeColor(50, 0, 100)).toBe('#eab308')
    expect(gradeColor(100, 0, 100)).toBe('#22c55e')
    expect(gradeColor(75, 0, 100)).not.toBe('#eab308')
    expect(gradeColor(-10, 0, 100)).toBe('#ef4444')
    expect(gradeColor(150, 0, 100)).toBe('#22c55e')
  })

  it('min == max возвращает жёлтый', () => {
    expect(gradeColor(5, 5, 5)).toBe('#eab308')
  })

  it('min > max нормализует шкалу', () => {
    expect(gradeColor(1, 5, 1)).toBe('#ef4444')
    expect(gradeColor(3, 5, 1)).toBe('#eab308')
    expect(gradeColor(5, 5, 1)).toBe('#22c55e')
  })

  it('значение вне шкалы зажимается к краю', () => {
    expect(gradeColor(-100, 1, 5)).toBe('#ef4444')
    expect(gradeColor(100, 1, 5)).toBe('#22c55e')
  })

  it('пустое значение не окрашивается', () => {
    expect(gradeColor(null, 1, 5)).toBeUndefined()
    expect(gradeColor(undefined, 1, 5)).toBeUndefined()
    expect(gradeColor(Number.NaN, 1, 5)).toBeUndefined()
  })
})
