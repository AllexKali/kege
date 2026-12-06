import { describe, expect, it } from 'vitest'

import type { AssignmentResponse, CalendarHomework, VariantResponse } from '../app/types/api'
import {
  assignmentHomeworkOptionLabel,
  calendarHomeworkHref,
  calendarHomeworkTitle,
  variantHomeworkOptionLabel
} from '../app/utils/homework'

function homework(overrides: Partial<CalendarHomework> = {}): CalendarHomework {
  return {
    id: 1,
    occurrence_start: '2026-11-10T10:00:00',
    assignment_id: null,
    variant_id: null,
    title: null,
    comment: null,
    sort_order: 1,
    assignment_title: null,
    variant_title: null,
    ...overrides
  }
}

function assignment(overrides: Partial<AssignmentResponse> = {}): AssignmentResponse {
  return {
    id: 8,
    test_template_id: 1,
    variant_title: 'КИМ 1',
    group_id: null,
    group_name: '10А',
    student_id: null,
    student_username: null,
    assigned_by: '00000000-0000-0000-0000-000000000000',
    start_time: null,
    deadline: null,
    soft_deadline: null,
    max_attempts: null,
    show_answers: true,
    show_solution: false,
    solution_from_attempt: 1,
    show_review: true,
    allow_resubmit_part2: false,
    mode: 'exam',
    show_intro: true,
    created_at: null,
    subject: 'informatics',
    ...overrides
  }
}

function variant(overrides: Partial<VariantResponse> = {}): VariantResponse {
  return {
    id: 3,
    external_kim: null,
    title: 'Подборка',
    is_public: false,
    author_id: null,
    tasks_count: 5,
    kind: 'topic',
    ...overrides
  }
}

describe('calendarHomeworkTitle', () => {
  it('предпочитает своё название', () => {
    expect(calendarHomeworkTitle(homework({
      title: '  Повторить  ',
      assignment_title: 'КИМ 1'
    }))).toBe('Повторить')
  })

  it('подписывает назначение и вариант', () => {
    expect(calendarHomeworkTitle(homework({ assignment_title: 'КИМ 1' })))
      .toBe('ДЗ: КИМ 1')
    expect(calendarHomeworkTitle(homework({ variant_title: 'Подборка' })))
      .toBe('Вариант: Подборка')
  })

  it('использует номер, если название не пришло', () => {
    expect(calendarHomeworkTitle(homework({ assignment_id: 5 })))
      .toBe('Назначение №5')
    expect(calendarHomeworkTitle(homework({ variant_id: 7 })))
      .toBe('Вариант №7')
    expect(calendarHomeworkTitle(homework())).toBe('Домашнее задание')
  })
})

describe('calendarHomeworkHref', () => {
  it('ведёт на назначение и ученику, и преподавателю', () => {
    const item = homework({ assignment_id: 4 })
    expect(calendarHomeworkHref(item, false)).toBe('/dashboard/assignments/4')
    expect(calendarHomeworkHref(item, true)).toBe('/dashboard/assignments/4')
  })

  it('показывает вариант только преподавателю', () => {
    const item = homework({ variant_id: 4 })
    expect(calendarHomeworkHref(item, true)).toBe('/dashboard/variants/4')
    expect(calendarHomeworkHref(item, false)).toBeNull()
  })

  it('не даёт ссылку без цели', () => {
    expect(calendarHomeworkHref(homework({ title: 'Своё' }), true)).toBeNull()
  })
})

describe('option labels', () => {
  it('собирает подпись назначения из варианта и цели', () => {
    expect(assignmentHomeworkOptionLabel(assignment())).toBe('КИМ 1 · 10А')
  })

  it('собирает подпись личного варианта', () => {
    expect(variantHomeworkOptionLabel(variant())).toBe('Подборка · подборка · 5 зад.')
    expect(variantHomeworkOptionLabel(variant({ kind: 'exam', title: 'КИМ 777' })))
      .toBe('КИМ 777 · вариант · 5 зад.')
  })
})
