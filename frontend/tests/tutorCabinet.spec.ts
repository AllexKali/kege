import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

import { describe, expect, it, vi } from 'vitest'

import { tutorAttendanceItems, useTutorApi } from '../app/composables/useTutorApi'
import {
  defaultTutorLessonsFilters,
  TUTOR_ATTENDANCE_OPTIONS,
  TUTOR_EXPIRED_POLICY_OPTIONS,
  isTutorPaymentExpired,
  resolveTutorTab,
  tutorBalanceFrom,
  tutorBalanceLabel,
  tutorDateLabel,
  tutorDeepLink,
  tutorHomeworkQuery,
  tutorLessonsQuery,
  tutorMoney,
  tutorPaymentsQuery,
  tutorTargetFromKey,
  tutorTargetKey,
  tutorValidUntilFromPackage,
  tutorValidityLabel,
  TUTOR_TABS
} from '../app/utils/tutor'

function source(relativePath: string): string {
  return readFileSync(resolve(process.cwd(), 'app', relativePath), 'utf8')
}

const tutorPage = source('pages/dashboard/tutor.vue')
const lessonsTab = source('components/tutor/TutorLessonsTab.vue')
const paymentsTab = source('components/tutor/TutorPaymentsTab.vue')
const packagesTab = source('components/tutor/TutorPackagesTab.vue')
const homeworkTab = source('components/tutor/TutorHomeworkTab.vue')
const settingsTab = source('components/tutor/TutorSettingsTab.vue')
const lessonModal = source('components/tutor/TutorLessonModal.vue')
const paymentModal = source('components/tutor/TutorPaymentModal.vue')
const balanceCard = source('components/tutor/TutorBalanceCard.vue')
const groupPage = source('pages/dashboard/tutor/groups/[id].vue')
const studentPage = source('pages/dashboard/students/[id].vue')
const navigation = source('composables/useNavigation.ts')

describe('кабинет репетитора: вкладки и навигация', () => {
  it('использует ровно пять вкладок и хранит активную в query', () => {
    expect(TUTOR_TABS.map(tab => tab.value)).toEqual([
      'lessons', 'payments', 'packages', 'homework', 'settings'
    ])
    expect(resolveTutorTab('payments')).toBe('payments')
    expect(resolveTutorTab('unknown')).toBe('lessons')
    expect(tutorPage).toContain('resolveTutorTab(route.query.tab)')
    expect(tutorPage).toContain('<UTabs')
    expect(tutorPage).toContain('router.replace({ query: { ...route.query, tab } })')
  })

  it('добавлен пункт меню и расширена карточка ученика', () => {
    expect(navigation).toContain('to: \'/dashboard/tutor\'')
    expect(studentPage).toContain('<TutorStudentBlock')
    expect(studentPage).toContain('student?.username')
  })

  it('не использует календарную сетку', () => {
    for (const text of [tutorPage, lessonsTab, paymentsTab, homeworkTab, groupPage]) {
      expect(text).not.toContain('UCalendar')
      expect(text).not.toContain('grid-cols-7')
    }
  })
})

describe('кабинет репетитора: фильтры и запросы', () => {
  it('передаёт фильтры бэкенду в snake_case и отбрасывает пустые значения', () => {
    const filters = defaultTutorLessonsFilters()
    filters.dateFrom = '2026-01-01'
    filters.studentId = 'student-1'
    filters.groupId = 3
    filters.status = 'проведено'
    filters.lessonType = 'репетиторское'

    expect(tutorLessonsQuery(filters)).toEqual({
      date_from: '2026-01-01',
      student_id: 'student-1',
      group_id: 3,
      status: 'проведено',
      lesson_type: 'репетиторское'
    })
    expect(tutorPaymentsQuery({ dateFrom: '', dateTo: '', studentId: '', groupId: null })).toEqual({})
    expect(tutorHomeworkQuery({ dateFrom: '', dateTo: '', studentId: '', groupId: 4, status: 'сдано' })).toEqual({
      group_id: 4,
      status: 'сдано'
    })
  })

  it('цель фильтра хранится на странице и сохраняется после операций', () => {
    expect(tutorPage).toContain('v-model:filters="lessonsFilters"')
    expect(tutorPage).toContain('v-model:filters="paymentsFilters"')
    expect(tutorPage).toContain('v-model:filters="homeworkFilters"')
    expect(tutorPage).toContain('watch(goalKey')
    expect(tutorPage).toContain('@changed="onChanged"')
    for (const tab of [lessonsTab, paymentsTab, homeworkTab]) {
      expect(tab).toContain('\'update:filters\'')
      expect(tab).toContain('tutorTargetKey(')
      expect(tab).toContain('tutorTargetFromKey(')
    }
  })

  it('клиент вызывает контракт /api/v1/tutor/* без изменений', async () => {
    const request = vi.fn(async () => ({}))
    vi.stubGlobal('useApi', () => ({ request }))

    const api = useTutorApi()
    await api.settings()
    await api.updateSettings({ expired_payment_policy: 'block_deduction' })
    await api.packages(true)
    await api.createPackage({ name: 'Пакет', balance_type: 'group', lessons_count: 8 })
    await api.updatePackage(5, { is_active: false })
    await api.deletePackage(5)
    await api.payments({ dateFrom: '', dateTo: '', studentId: '', groupId: null })
    await api.createPayment({ paid_at: '2026-01-01', lessons_count: 4, group_id: 3 })
    await api.updatePayment(7, { comment: 'исправлено' })
    await api.deletePayment(7)
    await api.lessons(defaultTutorLessonsFilters())
    await api.createLesson({ student_id: 'student-1', starts_at: '2026-01-01T10:00:00' })
    await api.updateLesson(9, { status: 'проведено' })
    await api.deleteLesson(9)
    await api.attendance(9)
    await api.updateAttendance(9, { items: [{ student_id: 'student-1', attendance: 'был' }] })
    await api.homework({ dateFrom: '', dateTo: '', studentId: '', groupId: null, status: '' })
    await api.createHomework({ text: 'Задание', student_id: 'student-1' })
    await api.updateHomework(11, { status: 'проверено' })
    await api.deleteHomework(11)
    await api.studentBalance('student-1')
    await api.groupBalance(3)
    await api.studentOverview('student-1')
    await api.groupOverview(3)

    const calls = request.mock.calls.map(([url, options]) => [url, (options as { method?: string })?.method])
    expect(calls).toEqual(expect.arrayContaining([
      ['/api/v1/tutor/settings', undefined],
      ['/api/v1/tutor/settings', 'PATCH'],
      ['/api/v1/tutor/packages', undefined],
      ['/api/v1/tutor/packages', 'POST'],
      ['/api/v1/tutor/packages/5', 'PATCH'],
      ['/api/v1/tutor/packages/5', 'DELETE'],
      ['/api/v1/tutor/payments', undefined],
      ['/api/v1/tutor/payments', 'POST'],
      ['/api/v1/tutor/payments/7', 'PATCH'],
      ['/api/v1/tutor/payments/7', 'DELETE'],
      ['/api/v1/tutor/lessons', undefined],
      ['/api/v1/tutor/lessons', 'POST'],
      ['/api/v1/tutor/lessons/9', 'PATCH'],
      ['/api/v1/tutor/lessons/9', 'DELETE'],
      ['/api/v1/tutor/lessons/9/attendance', undefined],
      ['/api/v1/tutor/lessons/9/attendance', 'PUT'],
      ['/api/v1/tutor/homework', undefined],
      ['/api/v1/tutor/homework', 'POST'],
      ['/api/v1/tutor/homework/11', 'PATCH'],
      ['/api/v1/tutor/homework/11', 'DELETE'],
      ['/api/v1/tutor/balances/students/student-1', undefined],
      ['/api/v1/tutor/balances/groups/3', undefined],
      ['/api/v1/tutor/students/student-1/overview', undefined],
      ['/api/v1/tutor/groups/3/overview', undefined]
    ]))
    const attendanceCall = request.mock.calls.find(([url, options]) =>
      url === '/api/v1/tutor/lessons/9/attendance' && (options as { method?: string })?.method === 'PUT')
    expect(attendanceCall?.[1]).toMatchObject({
      body: { items: [{ student_id: 'student-1', attendance: 'был' }] }
    })
    vi.unstubAllGlobals()
  })
})

describe('кабинет репетитора: баланс и оплаты', () => {
  it('показывает оплачено, списано, остаток и явный долг', () => {
    const balance = tutorBalanceFrom({ paid: 4, deducted: 6, remaining: -2, debt: 2 })
    expect(balance).toMatchObject({ paid: 4, deducted: 6, remaining: -2, debt: 2 })
    expect(tutorBalanceLabel(balance)).toEqual({ label: 'Долг: 2 занятия', color: 'error' })
    expect(tutorBalanceLabel(tutorBalanceFrom({ paid: 3, deducted: 1, remaining: 2 }))).toEqual({
      label: 'Осталось 2 занятия',
      color: 'success'
    })
    for (const field of ['Оплачено', 'Списано', 'Осталось']) {
      expect(balanceCard).toContain(field)
    }
    expect(balanceCard).toContain('tutorBalanceLabel')
    expect(source('utils/tutor.ts')).toContain('debt: Number(source?.debt')
  })

  it('групповой баланс берётся из ответа группы и не умножается на участников', () => {
    expect(groupPage).toContain('api.groupOverview(groupId.value)')
    expect(groupPage).toContain(':balance="overview?.balance"')
    expect(groupPage).toContain('на участников не делится')
    expect(groupPage).toContain('attendance[lesson.id]')
  })

  it('срок оплаты computes из даты оплаты и пакета; истёкшая оплата помечается', () => {
    const now = new Date('2026-06-15T12:00:00Z')
    expect(isTutorPaymentExpired(null, now)).toBe(false)
    expect(isTutorPaymentExpired('2026-06-20', now)).toBe(false)
    expect(isTutorPaymentExpired('2026-06-01', now)).toBe(true)
    expect(tutorValidUntilFromPackage('2026-01-10', { validity_type: 'days', validity_value: 10 })).toBe('2026-01-20')
    expect(tutorValidUntilFromPackage('2026-01-10', { validity_type: 'months', validity_value: 2 })).toBe('2026-03-10')
    expect(tutorValidUntilFromPackage('2026-01-10', { validity_type: 'unlimited', validity_value: null })).toBeNull()

    expect(paymentsTab).toContain('valid_until-cell')
    expect(paymentsTab).toContain('isTutorPaymentExpired(item.valid_until)')
    expect(paymentsTab).toContain('title="Срок оплаты истёк"')
    expect(paymentModal).toContain('tutorValidUntilFromPackage(form.paidAt, pkg)')
    expect(paymentModal).toContain('pkg.is_active')
    expect(packagesTab).toContain('api.packages(true)')
  })

  it('после CRUD обновляются и список, и баланс', () => {
    for (const tab of [lessonsTab, paymentsTab]) {
      expect(tab).toContain('balances.refresh(')
      expect(tab).toContain('emit(\'changed\')')
      expect(tab).toContain('await load()')
    }
    expect(tutorPage).toContain('loadSelectedBalance()')
  })
})

describe('кабинет репетитора: занятия, посещаемость и ДЗ', () => {
  it('список отметок посещаемости содержит все required статусы и комментарий', () => {
    expect(TUTOR_ATTENDANCE_OPTIONS.map(option => option.value)).toEqual([
      'не отмечен', 'был', 'не был', 'предупредил_уважительная_причина', 'болеет'
    ])
    const modal = lessonModal
    expect(modal).toContain('TUTOR_ATTENDANCE_OPTIONS')
    expect(modal).toContain('attendanceName(row)')
    expect(modal).toContain('placeholder="Комментарий"')
    expect(modal).toContain('api.updateAttendance(lessonId')
    // На списание влияет статус занятия, а не отметки участников.
    expect(modal).toContain('Не влияет на списание')
  })

  it('статус ДЗ меняется вручную отдельным элементом в строке', () => {
    expect(homeworkTab).toContain('async function setStatus(')
    expect(homeworkTab).toContain('api.updateHomework(item.id, { status: value })')
    expect(homeworkTab).toContain('@update:model-value')
    expect(homeworkTab).toContain('TUTOR_HOMEWORK_STATUS_OPTIONS')
  })

  it('удаление всегда подтверждается через UModal', () => {
    for (const tab of [lessonsTab, paymentsTab, packagesTab, homeworkTab]) {
      expect(tab).toContain('<TutorConfirmModal')
      expect(tab).toContain('@confirm="confirmDelete"')
    }
  })

  it('пустые состояния и ошибки показываются в списках', () => {
    for (const tab of [lessonsTab, paymentsTab, packagesTab, homeworkTab]) {
      expect(tab).toContain('<UAlert')
      expect(tab).toContain('errorMessage')
      expect(tab).toContain('пока нет')
    }
    expect(lessonsTab).toContain('Нет занятий по выбранным фильтрам')
    expect(paymentsTab).toContain('Нет оплат по выбранным фильтрам')
    expect(homeworkTab).toContain('Нет ДЗ по выбранным фильтрам')
  })
})

describe('кабинет репетитора: настройки и утилиты', () => {
  it('политики истёкших оплат и списывающие статусы редактируются', () => {
    expect(TUTOR_EXPIRED_POLICY_OPTIONS.map(option => option.value)).toEqual([
      'warning_only', 'block_deduction', 'ignore_in_balance'
    ])
    expect(settingsTab).toContain('TUTOR_EXPIRED_POLICY_OPTIONS')
    expect(settingsTab).toContain('TUTOR_DEDUCTABLE_STATUSES')
    expect(settingsTab).toContain('api.updateSettings(')
    expect(settingsTab).toContain('Списывать занятие при статусе')
    expect(settingsTab).toContain('api.settings()')
  })

  it('deep-link переносит вкладку, цель и флаг создания формы', () => {
    expect(tutorDeepLink('payments', { studentId: 'student-1', create: true })).toEqual({
      path: '/dashboard/tutor',
      query: { tab: 'payments', student_id: 'student-1', create: '1' }
    })
    expect(tutorTargetKey({ student_id: 'student-1' })).toBe('student:student-1')
    expect(tutorTargetFromKey('group:7')).toEqual({ studentId: '', groupId: 7 })
  })

  it('форматSummary: деньги, даты, валидность и ответ attendance', () => {
    expect(tutorMoney(1200)).toContain('1')
    expect(tutorMoney(1200)).toContain('₽')
    expect(tutorMoney(null)).toBe('—')
    expect(tutorDateLabel(null)).toBe('—')
    expect(tutorValidityLabel({ validity_type: 'unlimited', validity_value: null })).toBe('Бессрочно')
    expect(tutorValidityLabel({ validity_type: 'months', validity_value: 3 })).toBe('3 месяца')
    expect(tutorAttendanceItems([{ student_id: 's1', attendance: 'был', comment: null }])).toHaveLength(1)
    expect(tutorAttendanceItems({ items: [{ student_id: 's1', attendance: 'болеет', comment: null }] })).toHaveLength(1)
    expect(tutorAttendanceItems(null)).toEqual([])
  })
})
