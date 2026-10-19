// Тесты решения «показывать ли общее условие над текстом задания».
import { describe, expect, it } from 'vitest'

import { shouldShowStimulus } from '../app/utils/stimulus'

describe('shouldShowStimulus', () => {
  it('скрывает условие, когда оно дублирует текст задания (импорт 19)', () => {
    const stimulus = { content: '<p>Два игрока…</p>' }
    expect(shouldShowStimulus(stimulus, '<p>Два игрока…</p>')).toBe(false)
    expect(shouldShowStimulus(stimulus, '  <p>Два игрока…</p>\n ')).toBe(false)
  })

  it('показывает условие для заданий 20/21 с собственным текстом', () => {
    const stimulus = { content: '<p>Два игрока…</p>' }
    expect(shouldShowStimulus(stimulus, '<p>Для игры из задания 19 найдите…</p>')).toBe(true)
  })

  it('ничего не показывает без условия', () => {
    expect(shouldShowStimulus(null, '<p>Текст</p>')).toBe(false)
    expect(shouldShowStimulus(undefined, '<p>Текст</p>')).toBe(false)
  })

  it('показывает условие без содержимого (только заголовок)', () => {
    expect(shouldShowStimulus({ content: '' }, '<p>Текст</p>')).toBe(true)
    expect(shouldShowStimulus({ title: 'Источник' }, '<p>Текст</p>')).toBe(true)
  })

  it('показывает условие, если текст задания редактировали после импорта', () => {
    const stimulus = { content: '<p>Общая часть</p>' }
    expect(shouldShowStimulus(stimulus, '<p>Общая часть — дополнена</p>')).toBe(true)
  })
})
