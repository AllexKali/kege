import type {
  TutorBalance,
  TutorExpiredPaymentPolicy,
  TutorHomeworkFilters,
  TutorLessonStatus,
  TutorLessonType,
  TutorLessonsFilters,
  TutorPackage,
  TutorPaymentsFilters,
  TutorSettingsResponse,
  TutorTab,
  TutorTargetKind
} from '~/types/api'

import { formatDateTime, parseUtc } from '~/utils/datetime'
import { plural } from '~/utils/plural'

/** Вкладки кабинета в порядке отображения. */
export const TUTOR_TABS: { value: TutorTab, label: string, icon: string }[] = [
  { value: 'lessons', label: 'Занятия', icon: 'i-lucide-calendar-check' },
  { value: 'payments', label: 'Оплаты', icon: 'i-lucide-wallet' },
  { value: 'packages', label: 'Пакеты', icon: 'i-lucide-package' },
  { value: 'homework', label: 'ДЗ', icon: 'i-lucide-book-open-check' },
  { value: 'settings', label: 'Настройки', icon: 'i-lucide-settings-2' }
]

export const TUTOR_LESSON_TYPE_OPTIONS: { label: string, value: TutorLessonType }[] = [
  { label: 'Репетиторское', value: 'репетиторское' },
  { label: 'Нерепетиторское', value: 'нерепетиторское' }
]

export const TUTOR_LESSON_STATUS_OPTIONS: { label: string, value: TutorLessonStatus }[] = [
  { label: 'Запланировано', value: 'запланировано' },
  { label: 'Проведено', value: 'проведено' },
  { label: 'Отменено', value: 'отменено' },
  { label: 'Неявка / поздняя отмена', value: 'неявка_поздняя_отмена' }
]

export const TUTOR_HOMEWORK_STATUS_OPTIONS = [
  { label: 'Задано', value: 'задано' as const },
  { label: 'Сдано', value: 'сдано' as const },
  { label: 'Проверено', value: 'проверено' as const }
]

/** Все статусы, которые можно отметить как списывающие занятие. */
export const TUTOR_DEDUCTABLE_STATUSES: TutorLessonStatus[] = [
  'запланировано',
  'проведено',
  'отменено',
  'неявка_поздняя_отмена'
]

export const TUTOR_EXPIRED_POLICY_OPTIONS: {
  label: string
  value: TutorExpiredPaymentPolicy
  description: string
}[] = [
  {
    label: 'Предупреждать',
    value: 'warning_only',
    description: 'Истёкшая оплата учитывается в остатке, показывается предупреждение.'
  },
  {
    label: 'Не списывать с истёкшей оплаты',
    value: 'block_deduction',
    description: 'Истёкшие оплаты не участвуют в доступном оплачиваемом остатке.'
  },
  {
    label: 'Не учитывать в остатке',
    value: 'ignore_in_balance',
    description: 'Истёкшие оплаты полностью исключаются из остатка.'
  }
]

export const TUTOR_ATTENDANCE_OPTIONS = [
  { label: 'Не отмечен', value: 'not_marked' as const },
  { label: 'Был', value: 'present' as const },
  { label: 'Не был', value: 'absent' as const },
  { label: 'Опоздал', value: 'late' as const },
  { label: 'Уважительная причина', value: 'excused' as const },
  { label: 'Болеет', value: 'sick' as const }
]

export function normalizeTutorAttendance(value: string | null | undefined): 'present' | 'absent' | 'late' | 'excused' | 'sick' | 'not_marked' {
  const map: Record<string, 'present' | 'absent' | 'late' | 'excused' | 'sick' | 'not_marked'> = {
    'present': 'present',
    'был': 'present',
    'absent': 'absent',
    'не был': 'absent',
    'late': 'late',
    'excused': 'excused',
    'предупредил_уважительная_причина': 'excused',
    'sick': 'sick',
    'болеет': 'sick',
    'not_marked': 'not_marked',
    'не отмечен': 'not_marked'
  }
  return map[value ?? ''] ?? 'not_marked'
}

export function tutorAttendanceLabel(value: string | null | undefined): string {
  const labels: Record<string, string> = {
    present: 'Был',
    absent: 'Не был',
    late: 'Опоздал',
    excused: 'Уважительная причина',
    sick: 'Болеет',
    not_marked: 'Не отмечен'
  }
  return labels[normalizeTutorAttendance(value)] ?? 'Не отмечен'
}

/** Значения по умолчанию из ТЗ — используются, если настроек ещё нет. */
export function defaultTutorSettings(): TutorSettingsResponse {
  return {
    teacher_id: '',
    expired_payment_policy: 'warning_only',
    deducting_statuses: ['проведено', 'неявка_поздняя_отмена']
  }
}

export function resolveTutorTab(value: unknown): TutorTab {
  return TUTOR_TABS.some(tab => tab.value === value) ? value as TutorTab : 'lessons'
}

export function defaultTutorLessonsFilters(): TutorLessonsFilters {
  return { dateFrom: '', dateTo: '', studentId: '', groupId: null, status: '', lessonType: '' }
}

export function defaultTutorPaymentsFilters(): TutorPaymentsFilters {
  return { dateFrom: '', dateTo: '', studentId: '', groupId: null }
}

export function defaultTutorHomeworkFilters(): TutorHomeworkFilters {
  return { dateFrom: '', dateTo: '', studentId: '', groupId: null, status: '' }
}

function compactQuery(source: Record<string, string | number | null | undefined>): Record<string, string | number> {
  const result: Record<string, string | number> = {}
  for (const [key, value] of Object.entries(source)) {
    if (value === null || value === undefined || value === '') {
      continue
    }
    result[key] = value
  }
  return result
}

/** Фильтры списка занятий в формате query бэкенда. */
export function tutorLessonsQuery(filters: TutorLessonsFilters): Record<string, string | number> {
  return compactQuery({
    date_from: filters.dateFrom,
    date_to: filters.dateTo,
    student_id: filters.studentId,
    group_id: filters.groupId,
    status: filters.status,
    lesson_type: filters.lessonType
  })
}

/** Фильтры списка оплат в формате query бэкенда. */
export function tutorPaymentsQuery(filters: TutorPaymentsFilters): Record<string, string | number> {
  return compactQuery({
    date_from: filters.dateFrom,
    date_to: filters.dateTo,
    student_id: filters.studentId,
    group_id: filters.groupId
  })
}

/** Фильтры списка ДЗ в формате query бэкенда. */
export function tutorHomeworkQuery(filters: TutorHomeworkFilters): Record<string, string | number> {
  return compactQuery({
    date_from: filters.dateFrom,
    date_to: filters.dateTo,
    student_id: filters.studentId,
    group_id: filters.groupId,
    status: filters.status
  })
}

/** Приводит ответ баланса к плоской структуре paid/deducted/remaining/debt. */
export function tutorBalanceFrom(payload?: TutorBalance | null): TutorBalance {
  const source = payload?.balance ?? payload
  const paid = Number(source?.paid ?? 0)
  const deducted = Number(source?.deducted ?? 0)
  const remaining = Number(source?.remaining ?? paid - deducted)
  return {
    paid,
    deducted,
    remaining,
    debt: Number(source?.debt ?? Math.max(0, -remaining)),
    student_id: source?.student_id ?? null,
    group_id: source?.group_id ?? null
  }
}

export function tutorBalanceLabel(balance?: TutorBalance | null): { label: string, color: 'success' | 'error' } {
  const value = tutorBalanceFrom(balance).remaining
  if (value < 0) {
    const count = Math.abs(value)
    return { label: `Долг: ${count} ${plural(count, 'занятие', 'занятия', 'занятий')}`, color: 'error' }
  }
  return { label: `Осталось ${value} ${plural(value, 'занятие', 'занятия', 'занятий')}`, color: 'success' }
}

/** Срок оплаты без значения — бессрочная оплата. */
export function isTutorPaymentExpired(validUntil?: string | null, now: Date = new Date()): boolean {
  if (!validUntil) {
    return false
  }
  if (/^\d{4}-\d{2}-\d{2}$/.test(validUntil)) {
    return new Date(`${validUntil}T23:59:59`).getTime() < now.getTime()
  }
  const date = parseUtc(validUntil)
  return !!date && date.getTime() < now.getTime()
}

export function tutorValidUntilFromPackage(
  paidAt: string,
  pkg: Pick<TutorPackage, 'validity_type' | 'validity_value'> | null
): string | null {
  if (!pkg || pkg.validity_type === 'unlimited' || !pkg.validity_value || pkg.validity_value <= 0) {
    return null
  }
  const start = /^\d{4}-\d{2}-\d{2}$/.test(paidAt) ? new Date(`${paidAt}T00:00:00`) : parseUtc(paidAt)
  if (!start || Number.isNaN(start.getTime())) {
    return null
  }
  const end = new Date(start)
  if (pkg.validity_type === 'days') {
    end.setDate(end.getDate() + pkg.validity_value)
  } else {
    end.setMonth(end.getMonth() + pkg.validity_value)
  }
  return `${end.getFullYear()}-${String(end.getMonth() + 1).padStart(2, '0')}-${String(end.getDate()).padStart(2, '0')}`
}

export function tutorValidityLabel(pkg: Pick<TutorPackage, 'validity_type' | 'validity_value'>): string {
  if (pkg.validity_type === 'unlimited' || !pkg.validity_value) {
    return 'Бессрочно'
  }
  const unit = pkg.validity_type === 'months'
    ? plural(pkg.validity_value, 'месяц', 'месяца', 'месяцев')
    : plural(pkg.validity_value, 'день', 'дня', 'дней')
  return `${pkg.validity_value} ${unit}`
}

export function tutorMoney(amount?: number | null): string {
  if (amount == null) {
    return '—'
  }
  return `${amount.toLocaleString('ru-RU')} ₽`
}

export function tutorTargetKey(
  target: { student_id?: string | null, group_id?: number | null },
  kind?: TutorTargetKind
): string {
  if (kind === 'student' || (!kind && target.student_id)) {
    return target.student_id ? `student:${target.student_id}` : ''
  }
  return target.group_id != null ? `group:${target.group_id}` : ''
}

export function tutorTargetFromKey(key: string): { studentId: string, groupId: number | null } {
  const [kind, ...rest] = key.split(':')
  const value = rest.join(':')
  if (kind === 'student' && value) {
    return { studentId: value, groupId: null }
  }
  const groupId = kind === 'group' ? Number(value) : Number.NaN
  return { studentId: '', groupId: Number.isFinite(groupId) && groupId > 0 ? groupId : null }
}

export function tutorTargetLabel(item: {
  student_id?: string | null
  student_name?: string | null
  group_id?: number | null
  group_name?: string | null
}): string {
  if (item.student_id) {
    return item.student_name || item.student_id
  }
  return item.group_name || (item.group_id != null ? `Группа №${item.group_id}` : '—')
}

/** Ссылка на вкладку кабинета с предвыбранной целью и автобкрытием формы. */
export function tutorDeepLink(
  tab: TutorTab,
  target: { studentId?: string, groupId?: number | null, create?: boolean } = {}
): { path: string, query: Record<string, string> } {
  const query: Record<string, string> = { tab }
  if (target.studentId) {
    query.student_id = target.studentId
  }
  if (target.groupId != null) {
    query.group_id = String(target.groupId)
  }
  if (target.create) {
    query.create = '1'
  }
  return { path: '/dashboard/tutor', query }
}

export function tutorDateLabel(value?: string | null): string {
  if (!value) {
    return '—'
  }
  return formatDateTime(value)
}

export function tutorStatusColor(status: TutorLessonStatus): 'success' | 'error' | 'warning' | 'info' | 'neutral' {
  if (status === 'проведено') return 'success'
  if (status === 'неявка_поздняя_отмена') return 'warning'
  if (status === 'отменено') return 'error'
  if (status === 'запланировано') return 'info'
  return 'neutral'
}
