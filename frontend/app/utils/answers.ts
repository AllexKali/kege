/**
 * Приводит ответ или ключ к читаемому виду: буквенные разделители (``\n``,
 * ``\r``, ``\t``) и обычные пробелы превращает в переводы строк, чтобы
 * табличные ответы (задания 25, 26, 27) отображались построчно.
 */
export function formatAnswerLines(value: string | null | undefined): string {
  if (!value) {
    return ''
  }
  return value
    .replace(/\\[nrt]/g, '\n')
    .split('\n')
    .map(line => line.replace(/[ \t]+/g, ' ').trim())
    .filter(Boolean)
    .join('\n')
}

/** Размеры таблицы ответа для задания с данным номером ЕГЭ. */
export interface AnswerTableConfig {
  rows: number
  cols: number
}

/**
 * Задания с табличным ответом: 25 — таблица 10×2, задания 26 и 27 — 1×2.
 * Для остальных заданий возвращает `null` (ответ вводится строкой).
 */
export function answerTableConfig(number: number): AnswerTableConfig | null {
  if (number === 25) {
    return { rows: 10, cols: 2 }
  }
  if (number === 26 || number === 27) {
    return { rows: 1, cols: 2 }
  }
  return null
}
