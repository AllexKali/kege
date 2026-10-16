/**
 * Разбор файла обмена `kege-variant/1` на фронтенде (ТЗ, раздел 8).
 *
 * Перед отправкой в `POST /api/v1/tasks/variants/import-json` файл проверяется
 * здесь, чтобы преподаватель сразу видел понятную ошибку, а не 422 от сервера.
 * Логика повторяет схему `VariantDocument` из `app/api/constructor.py`.
 */
import type { AnswerType } from './answerWidgets'

export const VARIANT_FORMAT = 'kege-variant/1'

/** Типы ответа, для которых правильный ответ обязателен (как на backend). */
const KEY_REQUIRED: ReadonlySet<string> = new Set([
  'text',
  'table',
  'matching',
  'gap_table',
  'sequence_order',
  'multi_select'
])

const KNOWN_TYPES: ReadonlySet<string> = new Set<AnswerType>([
  'text',
  'table',
  'matching',
  'gap_table',
  'sequence_order',
  'multi_select',
  'short_text',
  'extended'
])

export interface ParsedVariantDocument {
  format: string
  subject: string
  title: string
  kind: 'exam' | 'topic'
  year?: number | null
  is_public?: boolean
  stimuli: Array<{ ref: string, kind?: string, title?: string | null, content?: string }>
  tasks: Array<Record<string, unknown>>
}

export interface ParseResult {
  ok: boolean
  errors: string[]
  document?: ParsedVariantDocument
}

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

/**
 * Проверяет уже разобранный объект. Возвращает список понятных ошибок
 * (пустой список — документ корректен).
 */
export function validateVariantDocument(value: unknown): string[] {
  const errors: string[] = []
  if (!isObject(value)) {
    return ['Ожидается JSON-объект с вариантом']
  }

  if (value.format && value.format !== VARIANT_FORMAT) {
    errors.push(`Ожидается формат ${VARIANT_FORMAT}, получен «${String(value.format)}»`)
  }
  if (typeof value.subject !== 'string' || !value.subject.trim()) {
    errors.push('Не указан предмет (subject)')
  }
  if (typeof value.title !== 'string' || !value.title.trim()) {
    errors.push('Не указано название варианта (title)')
  }
  if (value.kind !== undefined && value.kind !== 'exam' && value.kind !== 'topic') {
    errors.push('kind должен быть «exam» или «topic»')
  }

  const stimuli = value.stimuli
  const refs = new Set<string>()
  if (stimuli !== undefined) {
    if (!Array.isArray(stimuli)) {
      errors.push('stimuli должен быть массивом')
    } else {
      stimuli.forEach((stimulus, index) => {
        if (!isObject(stimulus)) {
          errors.push(`stimuli[${index}]: ожидается объект`)
          return
        }
        const ref = stimulus.ref
        if (typeof ref !== 'string' || !ref.trim()) {
          errors.push(`stimuli[${index}]: не указан ref`)
        } else if (refs.has(ref)) {
          errors.push(`stimuli[${index}]: повторяющийся ref «${ref}»`)
        } else {
          refs.add(ref)
        }
      })
    }
  }

  const tasks = value.tasks
  if (tasks !== undefined && !Array.isArray(tasks)) {
    errors.push('tasks должен быть массивом')
  } else if (Array.isArray(tasks)) {
    if (tasks.length === 0) {
      errors.push('В варианте нет ни одного задания')
    }
    tasks.forEach((task, index) => {
      if (!isObject(task)) {
        errors.push(`tasks[${index}]: ожидается объект`)
        return
      }
      if (!Number.isInteger(task.exam_number)) {
        errors.push(`tasks[${index}]: не указан номер задания (exam_number)`)
      }
      const answerType = typeof task.answer_type === 'string' ? task.answer_type : 'text'
      if (!KNOWN_TYPES.has(answerType)) {
        errors.push(`tasks[${index}]: неизвестный тип ответа «${answerType}»`)
      }
      if (KEY_REQUIRED.has(answerType) && !String(task.key ?? '').trim()) {
        errors.push(`tasks[${index}]: нужен правильный ответ (key) для типа «${answerType}»`)
      }
      if (answerType === 'extended') {
        const spec = task.answer_spec
        const fields = isObject(spec) ? spec.fields : undefined
        if (!Array.isArray(fields) || fields.length === 0) {
          errors.push(`tasks[${index}]: для развёрнутого ответа опишите подполя (fields)`)
        }
      }
      const ref = task.stimulus_ref
      if (typeof ref === 'string' && ref && !refs.has(ref)) {
        errors.push(`tasks[${index}]: ссылка на неизвестное условие «${ref}»`)
      }
    })
  }

  return errors
}

/** Разбирает текст файла (строку JSON) и проверяет его. */
export function parseVariantDocument(text: string): ParseResult {
  let parsed: unknown
  try {
    parsed = JSON.parse(text)
  } catch (error) {
    return { ok: false, errors: [`Не удалось разобрать JSON: ${(error as Error).message}`] }
  }

  const errors = validateVariantDocument(parsed)
  if (errors.length) {
    return { ok: false, errors }
  }
  return { ok: true, errors: [], document: parsed as ParsedVariantDocument }
}
