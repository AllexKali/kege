import type { Subject } from '~/types/api'

/**
 * Человекочитаемое название предмета по коду (Этап 1).
 *
 * Если справочник ещё не загружен или код в нём отсутствует — возвращаем сам
 * код, чтобы интерфейс не ломался из-за рассинхрона.
 */
export function subjectName(code: string, catalog: Subject[]): string {
  return catalog.find(subject => subject.code === code)?.name ?? code
}

/** Названия набора предметов по кодам (для бейджей). */
export function subjectNames(codes: string[], catalog: Subject[]): string[] {
  return codes.map(code => subjectName(code, catalog))
}
