// Тесты решения «показывать ли общее условие над текстом задания».
import { describe, expect, it } from 'vitest'

import { groupNumbersLabel, shouldShowStimulus, stimulusSelectLabel } from '../app/utils/stimulus'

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

describe('groupNumbersLabel', () => {
  it('использует сохранённую подпись группы (ручная правка)', () => {
    expect(groupNumbersLabel('16–17', [{ exam_number: 16 }])).toBe('16–17')
    expect(groupNumbersLabel('  9–12 ', [])).toBe('9–12')
  })

  it('выводит подпись из состава: диапазон, не одиночный номер', () => {
    expect(groupNumbersLabel(null, [{ exam_number: 21 }, { exam_number: 19 }, { exam_number: 20 }])).toBe('19–21')
  })

  it('одиночный участник — один номер', () => {
    expect(groupNumbersLabel(undefined, [{ exam_number: 19 }])).toBe('19')
  })

  it('берёт exam_number, иначе number', () => {
    expect(groupNumbersLabel(null, [{ number: 5 }, { number: 7 }])).toBe('5–7')
    expect(groupNumbersLabel(null, [{ exam_number: null, number: 9 }, { exam_number: 11 }])).toBe('9–11')
  })

  it('пустой состав без сохранённой подписи — пусто', () => {
    expect(groupNumbersLabel(null, [])).toBe('')
    expect(groupNumbersLabel(null)).toBe('')
  })
})

describe('stimulusSelectLabel', () => {
  it('подпись группы приоритетнее заголовка', () => {
    expect(stimulusSelectLabel({ numbers: '19–21', title: 'КИМ 98003' })).toBe('№19–21')
  })

  it('без подписи — заголовок, иначе фолбэк', () => {
    expect(stimulusSelectLabel({ numbers: null, title: 'Источник' })).toBe('Источник')
    expect(stimulusSelectLabel({ numbers: null, title: null }, 'text')).toBe('text')
    expect(stimulusSelectLabel(null, 'fallback')).toBe('fallback')
  })
})
