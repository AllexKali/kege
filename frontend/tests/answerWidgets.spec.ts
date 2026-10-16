// Тесты чистой логики виджетов Части 1 (`app/utils/answerWidgets.ts`).
import { describe, expect, it } from 'vitest'

import {
  answerSlotCount,
  answerTypeLabel,
  isAnswerComplete,
  isDigitChosen,
  isMultiSelectType,
  isPositionalType,
  isTextType,
  joinDigits,
  moveItem,
  normalizeDigits,
  slotValues,
  specItems,
  specOptions,
  specRows,
  splitDigits,
  toggleDigit
} from '../app/utils/answerWidgets'

describe('классификация типов ответа', () => {
  it('позиционные типы — matching/gap_table/sequence_order', () => {
    expect(isPositionalType('matching')).toBe(true)
    expect(isPositionalType('gap_table')).toBe(true)
    expect(isPositionalType('sequence_order')).toBe(true)
    expect(isPositionalType('multi_select')).toBe(false)
    expect(isPositionalType('short_text')).toBe(false)
  })

  it('множественный выбор и текстовые типы', () => {
    expect(isMultiSelectType('multi_select')).toBe(true)
    expect(isTextType('short_text')).toBe(true)
    expect(isTextType('text')).toBe(true)
    expect(isTextType('table')).toBe(true)
    expect(isTextType('matching')).toBe(false)
  })

  it('человекочитаемые подписи', () => {
    expect(answerTypeLabel('matching')).toBe('Соответствие')
    expect(answerTypeLabel('unknown')).toBe('unknown')
  })
})

describe('нормализация и слоты', () => {
  it('убирает разделители как normalize_digits', () => {
    expect(normalizeDigits('2 3,1;4-5')).toBe('23145')
    expect(normalizeDigits(null)).toBe('')
  })

  it('splitDigits возвращает по цифре на слот', () => {
    expect(splitDigits('2 3 1')).toEqual(['2', '3', '1'])
  })

  it('slotValues добивает/обрезает до нужной длины', () => {
    expect(slotValues('23', 4)).toEqual(['2', '3', '', ''])
    expect(slotValues('1234', 2)).toEqual(['1', '2'])
    expect(slotValues('', 2)).toEqual(['', ''])
  })

  it('joinDigits склеивает непустые слоты', () => {
    expect(joinDigits(['2', '', 3, null])).toBe('23')
    expect(joinDigits([])).toBe('')
  })
})

describe('множественный выбор', () => {
  it('toggleDigit добавляет и убирает цифру, сортируя результат', () => {
    expect(toggleDigit('', '3')).toBe('3')
    expect(toggleDigit('3', '1')).toBe('13')
    expect(toggleDigit('13', '3')).toBe('1')
  })

  it('isDigitChosen проверяет наличие', () => {
    expect(isDigitChosen('13', '1')).toBe(true)
    expect(isDigitChosen('13', '2')).toBe(false)
  })
})

describe('перестановка', () => {
  it('moveItem переставляет элементы', () => {
    expect(moveItem(['a', 'b', 'c'], 0, 2)).toEqual(['b', 'c', 'a'])
    expect(moveItem(['a', 'b', 'c'], 1, 0)).toEqual(['b', 'a', 'c'])
  })

  it('moveItem не меняет массив при некорректных индексах', () => {
    expect(moveItem(['a', 'b'], -1, 0)).toEqual(['a', 'b'])
    expect(moveItem(['a', 'b'], 0, 5)).toEqual(['a', 'b'])
    expect(moveItem(['a', 'b'], 1, 1)).toEqual(['a', 'b'])
  })
})

describe('чтение разметки answer_spec', () => {
  it('answerSlotCount по rows/cells/items', () => {
    expect(answerSlotCount('matching', { rows: ['А', 'Б'], options: [] })).toBe(2)
    expect(answerSlotCount('gap_table', { cells: ['1', '2', '3'], options: [] })).toBe(3)
    expect(answerSlotCount('sequence_order', { items: ['А'] })).toBe(1)
    expect(answerSlotCount('short_text', { accepted: [] })).toBe(0)
  })

  it('specRows читает rows или cells', () => {
    expect(specRows({ rows: ['А'] })).toEqual(['А'])
    expect(specRows({ cells: ['1'] })).toEqual(['1'])
    expect(specRows(null)).toEqual([])
  })

  it('specOptions и specItems', () => {
    expect(specOptions({ options: ['1', '2'] })).toEqual(['1', '2'])
    expect(specItems({ items: ['X'] })).toEqual(['X'])
    expect(specOptions(undefined)).toEqual([])
  })
})

describe('полнота ответа', () => {
  const matchingSpec = { rows: ['А', 'Б'], options: ['1', '2', '3'] }

  it('позиционный ответ полон, только когда заполнены все слоты', () => {
    expect(isAnswerComplete('matching', matchingSpec, '23')).toBe(true)
    expect(isAnswerComplete('matching', matchingSpec, '2')).toBe(false)
    expect(isAnswerComplete('matching', matchingSpec, '')).toBe(false)
  })

  it('множественный выбор — хотя бы один вариант', () => {
    expect(isAnswerComplete('multi_select', { options: ['a'] }, '1')).toBe(true)
    expect(isAnswerComplete('multi_select', { options: ['a'] }, '')).toBe(false)
  })

  it('текстовые типы — непустая строка', () => {
    expect(isAnswerComplete('short_text', null, 'Иван')).toBe(true)
    expect(isAnswerComplete('short_text', null, '   ')).toBe(false)
  })
})
