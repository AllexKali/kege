/**
 * Presentation-only сортировка графиков и таблиц.
 *
 * Сортировка меняет только видимый порядок уже загруженных строк: запросы,
 * расчёты и состав выборки не затрагиваются. Пустые значения («—») всегда
 * в конце независимо от направления, равные значения сохраняют исходный
 * порядок (стабильная сортировка).
 */

export type SortDirection = 'asc' | 'desc'

export interface SortPreference<F extends string = string> {
  field: F
  direction: SortDirection
}

export type SortValue = number | string | null | undefined

function isMissing(value: SortValue): boolean {
  return value == null || value === '' || (typeof value === 'number' && !Number.isFinite(value))
}

/**
 * Сравнение двух отображаемых значений: отсутствующие всегда в конце,
 * строки — по-русски, числа — численно, направление переворачивает
 * только сравнение присутствующих значений.
 */
export function compareSortValues(
  a: SortValue,
  b: SortValue,
  direction: SortDirection = 'asc'
): number {
  const aMissing = isMissing(a)
  const bMissing = isMissing(b)
  if (aMissing && bMissing) {
    return 0
  }
  if (aMissing) {
    return 1
  }
  if (bMissing) {
    return -1
  }
  const compared = typeof a === 'number' && typeof b === 'number'
    ? a - b
    : String(a).localeCompare(String(b), 'ru')
  return direction === 'desc' ? -compared : compared
}

/** Стабильная сортировка копии массива: равные элементы не меняют порядок. */
export function stableSorted<T>(items: readonly T[], compare: (a: T, b: T) => number): T[] {
  return items
    .map((item, index) => ({ item, index }))
    .sort((left, right) => compare(left.item, right.item) || left.index - right.index)
    .map(entry => entry.item)
}

/** Сортировка по выбранному полю через карту «поле → значение строки». */
export function sortByPreference<T, F extends string>(
  items: readonly T[],
  preference: SortPreference<F>,
  getters: Record<F, (item: T) => SortValue>
): T[] {
  const getter = getters[preference.field]
  return stableSorted(items, (a, b) =>
    compareSortValues(getter(a), getter(b), preference.direction)
  )
}

function storage(): Storage | null {
  try {
    return typeof localStorage === 'undefined' ? null : localStorage
  } catch {
    return null
  }
}

/**
 * Читает предпочтение сортировки из localStorage. Устаревшее или
 * неизвестное значение игнорируется и возвращается default.
 */
export function readSortPreference<F extends string>(
  key: string,
  fields: readonly F[],
  fallback: SortPreference<F>
): SortPreference<F> {
  try {
    const raw = storage()?.getItem(key)
    if (!raw) {
      return fallback
    }
    const parsed: unknown = JSON.parse(raw)
    if (
      parsed != null
      && typeof parsed === 'object'
      && 'field' in parsed
      && fields.includes(parsed.field as F)
      && ((parsed as SortPreference<F>).direction === 'asc'
        || (parsed as SortPreference<F>).direction === 'desc')
    ) {
      const preference = parsed as SortPreference<F>
      return { field: preference.field, direction: preference.direction }
    }
    return fallback
  } catch {
    return fallback
  }
}

/** Сохраняет предпочтение сортировки; недоступное хранилище игнорируется. */
export function writeSortPreference<F extends string>(key: string, preference: SortPreference<F>): void {
  try {
    storage()?.setItem(key, JSON.stringify(preference))
  } catch {
    // Браузер запрещает localStorage: сортировка работает до закрытия страницы.
  }
}

/** Строковое предпочтение (например, существующий `sortBy` mastery): чтение. */
export function readStringPreference(
  key: string,
  allowed: readonly string[],
  fallback: string
): string {
  try {
    const raw = storage()?.getItem(key)
    return raw != null && allowed.includes(raw) ? raw : fallback
  } catch {
    return fallback
  }
}

/** Строковое предпочтение: запись. */
export function writeStringPreference(key: string, value: string): void {
  try {
    storage()?.setItem(key, value)
  } catch {
    // Браузер запрещает localStorage: сортировка работает до закрытия страницы.
  }
}

/** Значение контрола сортировки вида «поле:направление». */
export function sortOptionValue(preference: SortPreference): string {
  return `${preference.field}:${preference.direction}`
}

/** Разбирает значение контрола сортировки обратно в предпочтение. */
export function parseSortOption<F extends string>(
  value: string,
  fields: readonly F[],
  fallback: SortPreference<F>
): SortPreference<F> {
  const [field, direction] = value.split(':')
  if (
    field != null
    && fields.includes(field as F)
    && (direction === 'asc' || direction === 'desc')
  ) {
    return { field: field as F, direction }
  }
  return fallback
}
