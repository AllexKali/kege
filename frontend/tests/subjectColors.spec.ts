// Тесты чистой логики цветов предметов (`utils/subjectColors.ts`).
import { describe, expect, it } from 'vitest'

import {
  DEFAULT_SUBJECT_COLORS,
  FALLBACK_SUBJECT_COLOR,
  SUBJECT_COLOR_KEYS,
  SUBJECT_COLOR_STYLES,
  isSubjectColorKey,
  parseColorOverrides,
  subjectColorKey,
  subjectColorStyle
} from '../app/utils/subjectColors'

describe('subjectColorKey', () => {
  it('использует дефолты: информатика — синий, обществознание — зелёный, история — amber', () => {
    expect(subjectColorKey('informatics')).toBe('blue')
    expect(subjectColorKey('social_studies')).toBe('green')
    expect(subjectColorKey('history')).toBe('amber')
  })

  it('переопределение пользователя важнее дефолта', () => {
    expect(subjectColorKey('informatics', { informatics: 'red' })).toBe('red')
    expect(subjectColorKey('history', { history: 'violet' })).toBe('violet')
  })

  it('без кода предмета — фолбэк', () => {
    expect(subjectColorKey(null)).toBe(FALLBACK_SUBJECT_COLOR)
    expect(subjectColorKey(undefined)).toBe(FALLBACK_SUBJECT_COLOR)
    expect(subjectColorKey('')).toBe(FALLBACK_SUBJECT_COLOR)
  })

  it('неизвестный предмет без переопределения — фолбэк', () => {
    expect(subjectColorKey('chemistry')).toBe(FALLBACK_SUBJECT_COLOR)
  })

  it('недопустимое переопределение игнорируется в пользу дефолта', () => {
    // Строгая типизация не мешает данным из localStorage — parseColorOverrides
    // чистит их, но subjectColorKey тоже должен быть устойчив.
    expect(subjectColorKey('informatics', { informatics: 'pink' as never })).toBe('blue')
  })
})

describe('subjectColorStyle', () => {
  it('возвращает стили из реестра по ключу цвета', () => {
    expect(subjectColorStyle('history')).toEqual(SUBJECT_COLOR_STYLES.amber)
    expect(subjectColorStyle('social_studies')).toEqual(SUBJECT_COLOR_STYLES.green)
  })

  it('учитывает переопределения', () => {
    expect(subjectColorStyle('history', { history: 'teal' })).toEqual(SUBJECT_COLOR_STYLES.teal)
  })
})

describe('isSubjectColorKey', () => {
  it('пропускает только ключи из палитры', () => {
    expect(isSubjectColorKey('blue')).toBe(true)
    expect(isSubjectColorKey('blue500')).toBe(false)
    expect(isSubjectColorKey(42)).toBe(false)
    expect(isSubjectColorKey(null)).toBe(false)
  })
})

describe('parseColorOverrides', () => {
  it('оставляет валидные пары «код → цвет»', () => {
    expect(parseColorOverrides({ informatics: 'red', history: 'teal' })).toEqual({
      informatics: 'red',
      history: 'teal'
    })
  })

  it('отбрасывает недопустимые значения и пустые коды', () => {
    expect(parseColorOverrides({ 'informatics': 'pink', '': 'red', 'history': 7 })).toEqual({})
  })

  it('не-объекты и массивы дают пустой результат', () => {
    expect(parseColorOverrides(null)).toEqual({})
    expect(parseColorOverrides('x')).toEqual({})
    expect(parseColorOverrides([1, 2])).toEqual({})
  })
})

describe('реестр', () => {
  it('у каждого цвета палитры есть стили, у каждого дефолтного предмета — ключ цвета', () => {
    for (const key of SUBJECT_COLOR_KEYS) {
      expect(SUBJECT_COLOR_STYLES[key].dot).toContain(key)
    }
    for (const key of Object.values(DEFAULT_SUBJECT_COLORS)) {
      expect(isSubjectColorKey(key)).toBe(true)
    }
  })
})
