/**
 * Цвета предметов для аналитики (ТЗ: информатика — синий, обществознание —
 * зелёный, история — amber). Преподаватель может переназначить цвет любого
 * предмета прямо в интерфейсе; переопределения хранятся в localStorage
 * (см. `composables/useSubjectColors.ts`).
 *
 * Чистая логика без Vue — покрыта тестами (`tests/subjectColors.spec.ts`).
 * Классы перечислены литералами, чтобы Tailwind включил их в сборку.
 */

/** Доступные цвета (ключи — как в Tailwind-палитре). */
export const SUBJECT_COLOR_KEYS = [
  'blue',
  'green',
  'amber',
  'red',
  'violet',
  'teal',
  'orange',
  'rose',
  'sky',
  'indigo'
] as const

export type SubjectColorKey = (typeof SUBJECT_COLOR_KEYS)[number]

export interface SubjectColorStyle {
  /** Цветной кружок-индикатор. */
  dot: string
  /** Мягкий бейдж с названием предмета. */
  badge: string
}

export const SUBJECT_COLOR_STYLES: Record<SubjectColorKey, SubjectColorStyle> = {
  blue: {
    dot: 'bg-blue-500',
    badge: 'bg-blue-500/10 text-blue-700 dark:text-blue-300'
  },
  green: {
    dot: 'bg-green-500',
    badge: 'bg-green-500/10 text-green-700 dark:text-green-300'
  },
  amber: {
    dot: 'bg-amber-500',
    badge: 'bg-amber-500/10 text-amber-700 dark:text-amber-300'
  },
  red: {
    dot: 'bg-red-500',
    badge: 'bg-red-500/10 text-red-700 dark:text-red-300'
  },
  violet: {
    dot: 'bg-violet-500',
    badge: 'bg-violet-500/10 text-violet-700 dark:text-violet-300'
  },
  teal: {
    dot: 'bg-teal-500',
    badge: 'bg-teal-500/10 text-teal-700 dark:text-teal-300'
  },
  orange: {
    dot: 'bg-orange-500',
    badge: 'bg-orange-500/10 text-orange-700 dark:text-orange-300'
  },
  rose: {
    dot: 'bg-rose-500',
    badge: 'bg-rose-500/10 text-rose-700 dark:text-rose-300'
  },
  sky: {
    dot: 'bg-sky-500',
    badge: 'bg-sky-500/10 text-sky-700 dark:text-sky-300'
  },
  indigo: {
    dot: 'bg-indigo-500',
    badge: 'bg-indigo-500/10 text-indigo-700 dark:text-indigo-300'
  }
}

/** Цвета по умолчанию: информатика — синий, обществознание — зелёный, история — amber. */
export const DEFAULT_SUBJECT_COLORS: Record<string, SubjectColorKey> = {
  informatics: 'blue',
  social_studies: 'green',
  history: 'amber'
}

/** Цвет для предметов без дефолта и переопределения. */
export const FALLBACK_SUBJECT_COLOR: SubjectColorKey = 'blue'

/** Является ли строка допустимым ключом цвета. */
export function isSubjectColorKey(value: unknown): value is SubjectColorKey {
  return typeof value === 'string' && (SUBJECT_COLOR_KEYS as readonly string[]).includes(value)
}

/**
 * Цвет предмета: переопределение пользователя важнее дефолта.
 * Без кода предмета — фолбэк (например, ещё не загруженный справочник).
 */
export function subjectColorKey(
  code: string | null | undefined,
  overrides: Record<string, SubjectColorKey> = {}
): SubjectColorKey {
  if (!code) {
    return FALLBACK_SUBJECT_COLOR
  }
  const override = overrides[code]
  if (override && isSubjectColorKey(override)) {
    return override
  }
  return DEFAULT_SUBJECT_COLORS[code] ?? FALLBACK_SUBJECT_COLOR
}

/** Стили (кружок/бейдж) для предмета с учётом переопределений. */
export function subjectColorStyle(
  code: string | null | undefined,
  overrides: Record<string, SubjectColorKey> = {}
): SubjectColorStyle {
  return SUBJECT_COLOR_STYLES[subjectColorKey(code, overrides)]
}

/**
 * Приводит произвольные данные из localStorage к валидным переопределениям:
 * не-объекты, чужие ключи и недопустимые значения отбрасываются.
 */
export function parseColorOverrides(raw: unknown): Record<string, SubjectColorKey> {
  if (typeof raw !== 'object' || raw === null || Array.isArray(raw)) {
    return {}
  }
  const result: Record<string, SubjectColorKey> = {}
  for (const [code, value] of Object.entries(raw)) {
    if (code && isSubjectColorKey(value)) {
      result[code] = value
    }
  }
  return result
}
