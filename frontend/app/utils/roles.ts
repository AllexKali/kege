import type { RoleName } from '~/types/api'

/** Русские названия ролей для интерфейса. */
export const ROLE_LABELS: Record<RoleName, string> = {
  student: 'Ученик',
  teacher: 'Учитель',
  admin: 'Админ'
}

/** Русское название роли; для неизвестной роли возвращает исходное значение. */
export function roleLabel(role: string): string {
  return ROLE_LABELS[role as RoleName] ?? role
}
