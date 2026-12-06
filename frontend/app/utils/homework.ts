import type { AssignmentResponse, CalendarHomework, VariantResponse } from '~/types/api'
import { formatDateTime } from '~/utils/datetime'

/** Заголовок ДЗ: своё название, затем название назначения или варианта. */
export function calendarHomeworkTitle(item: CalendarHomework): string {
  const custom = item.title?.trim()
  if (custom) {
    return custom
  }
  const assignment = item.assignment_title?.trim()
  if (assignment) {
    return `ДЗ: ${assignment}`
  }
  const variant = item.variant_title?.trim()
  if (variant) {
    return `Вариант: ${variant}`
  }
  if (item.assignment_id != null) {
    return `Назначение №${item.assignment_id}`
  }
  if (item.variant_id != null) {
    return `Вариант №${item.variant_id}`
  }
  return 'Домашнее задание'
}

/**
 * Куда ведёт ДЗ. Назначение доступно и ученику, а личный вариант — только
 * преподавателю: у ученика нет отдельной страницы варианта без назначения.
 */
export function calendarHomeworkHref(
  item: CalendarHomework,
  isTeacher: boolean
): string | null {
  if (item.assignment_id != null) {
    return `/dashboard/assignments/${item.assignment_id}`
  }
  if (item.variant_id != null && isTeacher) {
    return `/dashboard/variants/${item.variant_id}`
  }
  return null
}

/** Подпись назначения в выборе ДЗ. */
export function assignmentHomeworkOptionLabel(assignment: AssignmentResponse): string {
  const title = assignment.variant_title?.trim() || `Назначение №${assignment.id}`
  const target = assignment.group_name?.trim() || assignment.student_username?.trim()
  const deadline = assignment.deadline ? `до ${formatDateTime(assignment.deadline)}` : null
  return [title, target, deadline].filter(Boolean).join(' · ')
}

/** Подпись личного варианта в выборе ДЗ. */
export function variantHomeworkOptionLabel(variant: VariantResponse): string {
  const title = variant.title?.trim() || `Вариант №${variant.id}`
  const kind = variant.kind === 'topic' ? 'подборка' : 'вариант'
  return `${title} · ${kind} · ${variant.tasks_count} зад.`
}
