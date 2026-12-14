// Тесты чистой логики экрана проверки Части 2 (`utils/review.ts`).
import { describe, expect, it } from 'vitest'

import {
  annotationSpans,
  answerFieldText,
  answerFields,
  availableReasons,
  checklistScore,
  criterionScoresPayload,
  highlightSegments,
  initialCheckedElements,
  initialCriterionPoints,
  reviewAnswerFields,
  reviewQuote,
  scoreOptions,
  sumScores
} from '../app/utils/review'
import { apiErrorCode } from '../app/composables/useApi'

describe('scoreOptions', () => {
  it('строит шкалу с шагом 0.5 и включает максимум', () => {
    expect(scoreOptions(3)).toEqual([0, 0.5, 1, 1.5, 2, 2.5, 3])
  })

  it('добавляет максимум при нецелом шаге', () => {
    const options = scoreOptions(2.4, 1)
    expect(options[0]).toBe(0)
    expect(options[options.length - 1]).toBe(2.4)
  })
})

describe('sumScores', () => {
  it('складывает баллы и округляет до сотых', () => {
    expect(sumScores([{ points: 0.1 }, { points: 0.2 }])).toBe(0.3)
    expect(sumScores([{ points: 1.5 }, { points: 1 }])).toBe(2.5)
  })
})

describe('availableReasons', () => {
  it('берёт причины из рубрики, если они есть', () => {
    expect(availableReasons(['повтор', ' '])).toEqual(['повтор'])
  })

  it('возвращает заготовки, если рубрика пуста', () => {
    expect(availableReasons([]).length).toBeGreaterThan(0)
  })
})

describe('answerFieldText', () => {
  it('склеивает список в строки', () => {
    expect(answerFieldText(['раз', 'два'])).toBe('раз\nдва')
  })

  it('разворачивает план с отступами', () => {
    const text = answerFieldText([
      { text: 'Пункт 1', children: [{ text: 'Подпункт' }] }
    ])
    expect(text).toBe('Пункт 1\n  Подпункт')
  })

  it('пустое значение даёт пустую строку', () => {
    expect(answerFieldText(null)).toBe('')
  })

  it('HTML подполя превращается в текст для замечаний', () => {
    expect(answerFieldText('<p>Раз</p><p>Два</p>')).toBe('Раз\nДва')
    expect(answerFieldText('<ul><li>а</li><li>б</li></ul>')).toBe('а\nб')
    expect(answerFieldText('обычный текст')).toBe('обычный текст')
  })
})

describe('answerFields', () => {
  it('идёт по порядку полей из answer_spec', () => {
    const fields = answerFields(
      { fields: [{ label: 'Обоснование', type: 'text' }, { label: 'Примеры', type: 'list' }] },
      { Примеры: ['а', 'б'], Обоснование: 'Потому что' }
    )
    expect(fields.map(f => f.label)).toEqual(['Обоснование', 'Примеры'])
    expect(fields[0]!.text).toBe('Потому что')
    expect(fields[1]!.text).toBe('а\nб')
  })

  it('без разметки использует ключи ответа', () => {
    const fields = answerFields(null, { A: '1' })
    expect(fields).toEqual([{ label: 'A', text: '1' }])
  })
})

describe('reviewAnswerFields', () => {
  it('показывает краткий ответ Части 1 даже без payload', () => {
    expect(reviewAnswerFields(1, null, null, '42\\n43')).toEqual([
      { label: 'Краткий ответ', text: '42\n43' }
    ])
  })

  it('сохраняет пустой краткий ответ как видимое поле', () => {
    expect(reviewAnswerFields(1, null, null, '')).toEqual([
      { label: 'Краткий ответ', text: '' }
    ])
  })

  it('для Части 2 использует структурированные подполя', () => {
    expect(reviewAnswerFields(
      2,
      { fields: [{ label: 'Обоснование', type: 'text' }] },
      { Обоснование: 'Потому что' },
      'текст не используется'
    )).toEqual([{ label: 'Обоснование', text: 'Потому что' }])
  })
})

describe('highlightSegments', () => {
  it('без замечаний возвращает один сегмент', () => {
    expect(highlightSegments('abc', [])).toEqual([{ text: 'abc', ids: [] }])
  })

  it('режет текст по границам замечаний', () => {
    const segments = highlightSegments('abcdef', [{ id: 'x', start: 1, end: 3 }])
    expect(segments).toEqual([
      { text: 'a', ids: [] },
      { text: 'bc', ids: ['x'] },
      { text: 'def', ids: [] }
    ])
  })

  it('объединяет пересекающиеся замечания', () => {
    const segments = highlightSegments('abcd', [
      { id: 'x', start: 0, end: 3 },
      { id: 'y', start: 1, end: 4 }
    ])
    expect(segments).toEqual([
      { text: 'a', ids: ['x'] },
      { text: 'bc', ids: ['x', 'y'] },
      { text: 'd', ids: ['y'] }
    ])
  })

  it('игнорирует выходящие за текст диапазоны', () => {
    const segments = highlightSegments('ab', [{ id: 'x', start: 1, end: 99 }])
    expect(segments).toEqual([
      { text: 'a', ids: [] },
      { text: 'b', ids: ['x'] }
    ])
  })
})

describe('initialCriterionPoints', () => {
  const criteria = [
    { id: 'c1', code: '24.1', title: 'Первый', max_points: 2 },
    { id: 'c2', code: '24.2', title: 'Второй', max_points: 1 }
  ]

  it('без проверки все баллы нули', () => {
    expect(initialCriterionPoints(criteria, null)).toEqual([0, 0])
  })

  it('восстанавливает баллы по criterion_id', () => {
    const review = {
      id: 'r',
      status: 'draft' as const,
      total_score: 1.5,
      criterion_scores: [
        { id: 's1', criterion_id: 'c1', criterion_code: '24.1', criterion_title: 'Первый', max_points: 2, points: 1.5 },
        { id: 's2', criterion_id: 'c2', criterion_code: '24.2', criterion_title: 'Второй', max_points: 1, points: 1 }
      ],
      annotations: []
    }
    expect(initialCriterionPoints(criteria, review)).toEqual([1.5, 1])
  })

  it('находит критерий по названию, если id изменился', () => {
    const review = {
      id: 'r',
      status: 'done' as const,
      total_score: 1,
      criterion_scores: [
        { id: 's1', criterion_id: null, criterion_code: null, criterion_title: 'Второй', max_points: 1, points: 1 }
      ],
      annotations: []
    }
    expect(initialCriterionPoints(criteria, review)).toEqual([0, 1])
  })
})

describe('criterionScoresPayload', () => {
  it('собирает баллы в порядке критериев', () => {
    const criteria = [
      { id: 'c1', code: '24.1', title: 'Первый', max_points: 2 },
      { id: null, code: null, title: 'Второй', max_points: 1 }
    ]
    expect(criterionScoresPayload(criteria, [2, 0.5])).toEqual([
      { criterion_id: 'c1', criterion_code: '24.1', criterion_title: 'Первый', max_points: 2, points: 2, checked_elements: [] },
      { criterion_id: null, criterion_code: null, criterion_title: 'Второй', max_points: 1, points: 0.5, checked_elements: [] }
    ])
  })

  it('переносит отметки элементов checklist', () => {
    const criteria = [
      { id: 'c1', code: null, title: 'Первый', max_points: 2, mode: 'checklist' as const, scale: { 2: 2, 1: 1, 0: 0 } }
    ]
    expect(criterionScoresPayload(criteria, [1], [[0, 2]])).toEqual([
      {
        criterion_id: 'c1',
        criterion_code: null,
        criterion_title: 'Первый',
        max_points: 2,
        points: 1,
        checked_elements: [0, 2]
      }
    ])
  })
})

describe('checklistScore', () => {
  const criterion = { scale: { 3: 2, 2: 1, 0: 0 } }

  it('берёт баллы из шкалы по числу верных элементов', () => {
    expect(checklistScore(criterion, 3)).toBe(2)
    expect(checklistScore(criterion, 2)).toBe(1)
    expect(checklistScore(criterion, 0)).toBe(0)
  })

  it('берёт ближайшую нижнюю ступень для промежуточного числа', () => {
    expect(checklistScore(criterion, 1)).toBe(0)
    expect(checklistScore(criterion, 5)).toBe(2)
  })

  it('без шкалы возвращает 0', () => {
    expect(checklistScore({}, 3)).toBe(0)
  })
})

describe('initialCheckedElements', () => {
  it('возвращает пустые массивы без проверки', () => {
    const criteria = [
      { id: 'c1', title: 'Первый', max_points: 2, mode: 'checklist' as const },
      { id: 'c2', title: 'Второй', max_points: 1, mode: 'deduction' as const }
    ]
    expect(initialCheckedElements(criteria, null)).toEqual([[], []])
  })

  it('восстанавливает отметки checklist из проверки', () => {
    const criteria = [
      { id: 'c1', title: 'Первый', max_points: 2, mode: 'checklist' as const },
      { id: 'c2', title: 'Второй', max_points: 1, mode: 'deduction' as const }
    ]
    const review = {
      id: 'r',
      status: 'draft' as const,
      total_score: 2,
      criterion_scores: [
        { id: 's1', criterion_id: 'c1', criterion_code: null, criterion_title: 'Первый', max_points: 2, points: 2, checked_elements: [0, 1] },
        { id: 's2', criterion_id: 'c2', criterion_code: null, criterion_title: 'Второй', max_points: 1, points: 0, checked_elements: [] }
      ],
      annotations: []
    }
    expect(initialCheckedElements(criteria, review)).toEqual([[0, 1], []])
  })
})

describe('annotationSpans', () => {
  it('оставляет только замечания нужного подполя', () => {
    const annotations = [
      { id: 'a', criterion_id: 'c', points_delta: 1, field: 'Обоснование', start: 0, end: 3 },
      { id: 'b', criterion_id: 'c', points_delta: 1, field: 'Примеры', start: 0, end: 2 }
    ]
    expect(annotationSpans(annotations as never, 'Примеры')).toEqual([{ id: 'b', start: 0, end: 2 }])
  })

  it('подсвечивает замечание по сохранённому диапазону', () => {
    expect(annotationSpans([
      { id: 'fresh', criterion_id: null, points_delta: 0, field: 'Ответ', start: 2, end: 4 }
    ] as never, 'Ответ')).toEqual([{ id: 'fresh', start: 2, end: 4 }])
  })

  it('не подсвечивает устаревшую цитату', () => {
    expect(annotationSpans([
      { id: 'stale', criterion_id: null, points_delta: 0, field: 'Ответ', start: 0, end: 2, quote_stale: true }
    ] as never, 'Ответ')).toEqual([])
  })

  it('подсвечивает устаревшую цитату с валидным multiline диапазоном', () => {
    expect(annotationSpans([
      { id: 'multiline', criterion_id: null, points_delta: 0, field: 'Ответ', start: 0, end: 5, quote_stale: true }
    ] as never, 'Ответ', 'первая\nвторая')).toEqual([
      { id: 'multiline', start: 0, end: 5 }
    ])
  })
})

describe('apiErrorCode', () => {
  it('читает код из структурированной ошибки API', () => {
    expect(apiErrorCode({ data: { detail: { code: 'review_mismatch' } } })).toBe('review_mismatch')
  })

  it('читает код из структурированного поля data.code', () => {
    expect(apiErrorCode({ data: { code: 'review_mismatch' } })).toBe('review_mismatch')
  })

  it('не распознаёт код по фрагменту человекочитаемого сообщения', () => {
    expect(apiErrorCode({
      data: { detail: 'подтвердите allow_mismatch' }
    })).toBeNull()
  })
})

describe('reviewQuote', () => {
  it('не отправляет очищенную цитату rich-text', () => {
    expect(reviewQuote('<p>Текст</p>', 'Текст')).toBeNull()
  })

  it('сохраняет цитату обычного ответа', () => {
    expect(reviewQuote('Текст', 'Текст')).toBe('Текст')
  })
})
