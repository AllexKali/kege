import { describe, expect, it, vi } from 'vitest'

import { useCalendarApi } from '../app/composables/useCalendarApi'
import {
  normalizeTutorAttendance,
  tutorAttendanceLabel,
  TUTOR_ATTENDANCE_OPTIONS
} from '../app/utils/tutor'

describe('tutor calendar delta: attendance mapping', () => {
  it('attendance options use canonical codes and include all 6 statuses', () => {
    expect(TUTOR_ATTENDANCE_OPTIONS.map(option => option.value)).toEqual([
      'not_marked',
      'present',
      'absent',
      'late',
      'excused',
      'sick'
    ])
    expect(TUTOR_ATTENDANCE_OPTIONS.map(option => option.label)).toEqual([
      'Не отмечен',
      'Был',
      'Не был',
      'Опоздал',
      'Уважительная причина',
      'Болеет'
    ])
  })

  it('normalizes legacy Russian and canonical attendance values', () => {
    expect(normalizeTutorAttendance('был')).toBe('present')
    expect(normalizeTutorAttendance('не был')).toBe('absent')
    expect(normalizeTutorAttendance('предупредил_уважительная_причина')).toBe('excused')
    expect(normalizeTutorAttendance('болеет')).toBe('sick')
    expect(normalizeTutorAttendance('не отмечен')).toBe('not_marked')
    expect(normalizeTutorAttendance('present')).toBe('present')
    expect(normalizeTutorAttendance('late')).toBe('late')
    expect(normalizeTutorAttendance(undefined)).toBe('not_marked')
    expect(normalizeTutorAttendance('unknown')).toBe('not_marked')
  })

  it('returns Russian labels for canonical/legacy attendance values', () => {
    expect(tutorAttendanceLabel('present')).toBe('Был')
    expect(tutorAttendanceLabel('был')).toBe('Был')
    expect(tutorAttendanceLabel('absent')).toBe('Не был')
    expect(tutorAttendanceLabel('late')).toBe('Опоздал')
    expect(tutorAttendanceLabel('excused')).toBe('Уважительная причина')
    expect(tutorAttendanceLabel('sick')).toBe('Болеет')
    expect(tutorAttendanceLabel('not_marked')).toBe('Не отмечен')
  })
})

describe('calendar api: lesson/homework payload', () => {
  it('sends lesson fields and homework extended fields', async () => {
    const request = vi.fn(async () => ({}))
    vi.stubGlobal('useApi', () => ({ request }))

    const api = useCalendarApi()
    await api.create({
      title: 'Занятие',
      event_type: 'Занятие',
      starts_at: '2026-12-22T10:00:00Z',
      lesson_type: 'репетиторское',
      lesson_status: 'запланировано',
      duration_minutes: 60
    })

    await api.update(10, { lesson_status: 'проведено' }, 'occurrence', '2026-12-22T10:00:00Z')

    await api.createHomework(10, {
      occurrence_start: '2026-12-22T10:00:00Z',
      text: 'Решить вариант',
      status: 'задано',
      due_at: '2026-12-25T10:00:00Z',
      comment: '<p>Комментарий</p>'
    })

    expect(request).toHaveBeenNthCalledWith(1, '/api/v1/calendar/events', {
      method: 'POST',
      body: {
        title: 'Занятие',
        event_type: 'Занятие',
        starts_at: '2026-12-22T10:00:00Z',
        lesson_type: 'репетиторское',
        lesson_status: 'запланировано',
        duration_minutes: 60
      }
    })

    expect(request).toHaveBeenNthCalledWith(2, '/api/v1/calendar/events/10', {
      method: 'PATCH',
      body: { lesson_status: 'проведено' },
      query: { scope: 'occurrence', occurrence_start: '2026-12-22T10:00:00Z' }
    })

    expect(request).toHaveBeenNthCalledWith(3, '/api/v1/calendar/events/10/homework', {
      method: 'POST',
      body: {
        occurrence_start: '2026-12-22T10:00:00Z',
        text: 'Решить вариант',
        status: 'задано',
        due_at: '2026-12-25T10:00:00Z',
        comment: '<p>Комментарий</p>'
      }
    })

    vi.unstubAllGlobals()
  })
})
