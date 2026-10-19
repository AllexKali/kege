import type { SubjectColorKey } from '~/utils/subjectColors'

import { parseColorOverrides, subjectColorKey, subjectColorStyle } from '~/utils/subjectColors'

/**
 * Переопределяемые цвета предметов (экран аналитики).
 *
 * Дефолты: информатика — синий, обществознание — зелёный, история — amber
 * (см. `utils/subjectColors.ts`). Выбор пользователя хранится в localStorage
 * и переживает перезагрузку; сброс — `reset()`.
 */
export function useSubjectColors() {
  const STORAGE_KEY = 'kege:subject-colors'

  // Маппинг «код предмета → ключ цвета»; пустой объект = дефолты.
  const overrides = useState<Record<string, SubjectColorKey>>('subject-colors', () => ({}))
  const loaded = useState<boolean>('subject-colors-loaded', () => false)

  // Разовая загрузка из localStorage (SPA, ssr=false — доступен сразу).
  function load() {
    if (loaded.value) {
      return
    }
    loaded.value = true
    try {
      const raw = localStorage.getItem(STORAGE_KEY)
      if (raw) {
        overrides.value = parseColorOverrides(JSON.parse(raw))
      }
    } catch {
      // Повреждённые данные — работаем с дефолтами.
      overrides.value = {}
    }
  }

  function persist() {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(overrides.value))
    } catch {
      // localStorage недоступен (приватный режим) — цвет работает до перезагрузки.
    }
  }

  /** Ключ цвета для предмета (с учётом переопределений пользователя). */
  function colorKey(code: string | null | undefined): SubjectColorKey {
    load()
    return subjectColorKey(code, overrides.value)
  }

  /** Стили кружка/бейджа для предмета. */
  function colorStyle(code: string | null | undefined) {
    return subjectColorStyle(code, overrides.value)
  }

  /** Назначить цвет предмету (или вернуть дефолтный ключ — сброс). */
  function setColor(code: string, key: SubjectColorKey) {
    load()
    const defaultKey = subjectColorKey(code, {})
    if (key === defaultKey) {
      // Не храним то, что совпадает с дефолтом.
      const { [code]: _removed, ...rest } = overrides.value
      overrides.value = rest
    } else {
      overrides.value = { ...overrides.value, [code]: key }
    }
    persist()
  }

  /** Убрать переопределение предмета — вернётся дефолтный цвет. */
  function resetColor(code: string) {
    load()
    if (!(code in overrides.value)) {
      return
    }
    const { [code]: _removed, ...rest } = overrides.value
    overrides.value = rest
    persist()
  }

  /** Есть ли хоть одно переопределение (для кнопки «Сбросить всё»). */
  const hasOverrides = computed(() => Object.keys(overrides.value).length > 0)

  /** Сбросить все цвета к дефолтам. */
  function resetAll() {
    load()
    overrides.value = {}
    persist()
  }

  return { colorKey, colorStyle, setColor, resetColor, resetAll, hasOverrides }
}
