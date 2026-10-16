// Тесты проверки файла обмена `kege-variant/1` (`app/utils/variantDocument.ts`).
import { describe, expect, it } from 'vitest'

import { parseVariantDocument, validateVariantDocument, VARIANT_FORMAT } from '../app/utils/variantDocument'

function validDoc() {
  return {
    format: VARIANT_FORMAT,
    subject: 'history',
    title: 'Демо',
    kind: 'exam',
    year: 2027,
    stimuli: [{ ref: 's1', kind: 'text', content: 'источник' }],
    tasks: [
      {
        exam_number: 1,
        answer_type: 'matching',
        key: '23',
        text: 't',
        answer_spec: { rows: ['А', 'Б'], options: ['1', '2', '3'], key: '23' },
        stimulus_ref: 's1'
      },
      { exam_number: 8, answer_type: 'short_text', key: 'Иван', text: 't' }
    ]
  }
}

describe('validateVariantDocument', () => {
  it('принимает корректный документ', () => {
    expect(validateVariantDocument(validDoc())).toEqual([])
  })

  it('без поля format считает документ верным (формат по умолчанию)', () => {
    const doc = validDoc()
    delete (doc as Record<string, unknown>).format
    expect(validateVariantDocument(doc)).toEqual([])
  })

  it('сообщает о неверном формате', () => {
    const errors = validateVariantDocument({ ...validDoc(), format: 'kege-variant/2' })
    expect(errors.some(message => message.includes('kege-variant/1'))).toBe(true)
  })

  it('требует предмет и название', () => {
    const errors = validateVariantDocument({ format: VARIANT_FORMAT, tasks: [] })
    expect(errors).toContain('Не указан предмет (subject)')
    expect(errors).toContain('Не указано название варианта (title)')
  })

  it('ловит повторяющиеся ref условий', () => {
    const doc = validDoc()
    doc.stimuli = [
      { ref: 's1', kind: 'text', content: 'a' },
      { ref: 's1', kind: 'text', content: 'b' }
    ]
    const errors = validateVariantDocument(doc)
    expect(errors.some(message => message.includes('повторяющийся ref'))).toBe(true)
  })

  it('ловит ссылку на неизвестное условие', () => {
    const doc = validDoc()
    doc.tasks[0].stimulus_ref = 'missing'
    const errors = validateVariantDocument(doc)
    expect(errors.some(message => message.includes('неизвестное условие'))).toBe(true)
  })

  it('требует ключ для автоматически проверяемых типов', () => {
    const doc = validDoc()
    doc.tasks[0].key = ''
    const errors = validateVariantDocument(doc)
    expect(errors.some(message => message.includes('нужен правильный ответ'))).toBe(true)
  })

  it('требует подполя у развёрнутого ответа', () => {
    const doc = validDoc()
    doc.tasks[1] = { exam_number: 13, answer_type: 'extended', text: 't' } as never
    const errors = validateVariantDocument(doc)
    expect(errors.some(message => message.includes('подполя'))).toBe(true)
  })

  it('ловит неизвестный тип ответа', () => {
    const doc = validDoc()
    doc.tasks[0].answer_type = 'nope'
    const errors = validateVariantDocument(doc)
    expect(errors.some(message => message.includes('неизвестный тип ответа'))).toBe(true)
  })

  it('ловит пустой список заданий', () => {
    const doc = validDoc()
    doc.tasks = []
    expect(validateVariantDocument(doc)).toContain('В варианте нет ни одного задания')
  })

  it('отвергает не-объект', () => {
    expect(validateVariantDocument(null)).toEqual(['Ожидается JSON-объект с вариантом'])
    expect(validateVariantDocument([1, 2])).toEqual(['Ожидается JSON-объект с вариантом'])
  })
})

describe('parseVariantDocument', () => {
  it('разбирает корректный JSON', () => {
    const result = parseVariantDocument(JSON.stringify(validDoc()))
    expect(result.ok).toBe(true)
    expect(result.document?.subject).toBe('history')
    expect(result.document?.tasks).toHaveLength(2)
  })

  it('сообщает об ошибке синтаксиса JSON', () => {
    const result = parseVariantDocument('{ не json')
    expect(result.ok).toBe(false)
    expect(result.errors[0]).toContain('Не удалось разобрать JSON')
  })

  it('возвращает ошибки валидации без document', () => {
    const result = parseVariantDocument(JSON.stringify({ subject: 'history' }))
    expect(result.ok).toBe(false)
    expect(result.document).toBeUndefined()
  })
})
