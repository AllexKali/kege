import { describe, expect, it } from 'vitest'

import {
  assignmentModeLabel,
  attemptCountsCaption,
  attemptDurationMinutes,
  attemptStatKind,
  attemptStatusColor,
  attemptStatusLabel,
  attemptStatusTitle,
  averageStatEligibleFinishedDuration,
  homeworkOnTimeCount,
  presentHomeworkStatus,
  presentJournalResult,
  resolveAttemptCounts
} from '../app/utils/attemptStats'

describe('attemptStats: режимы и статусы попыток', () => {
  it('различает завершённую, черновик тренажёра и live-only контроль', () => {
    expect(attemptStatKind({ is_finished: true, stat_eligible: true })).toBe('finished')
    expect(attemptStatKind({
      mode: 'trainer',
      is_finished: false,
      is_draft: true,
      stat_eligible: true,
      is_live_only: false
    })).toBe('trainer_draft')
    expect(attemptStatKind({
      mode: 'exam',
      is_finished: false,
      is_draft: true,
      stat_eligible: false,
      is_live_only: true
    })).toBe('live_only')
    expect(attemptStatKind({ status: 'not_started' })).toBe('none')
  })

  it('подписывает trainer-черновик как учтённый, а live-only — как не в зачёте', () => {
    const draft = {
      mode: 'trainer' as const,
      is_finished: false,
      is_draft: true,
      stat_eligible: true,
      is_live_only: false
    }
    expect(attemptStatusLabel(draft)).toBe('Черновик тренажёра')
    expect(attemptStatusColor(draft)).toBe('info')

    const live = {
      mode: 'simulation' as const,
      is_finished: false,
      is_draft: true,
      stat_eligible: false,
      is_live_only: true
    }
    expect(attemptStatusLabel(live)).toBe('Новая попытка, не в зачёте')
    expect(attemptStatusTitle(live)).toBe('Незавершённая проверочная — не учитывается в статистике')
    expect(attemptStatusLabel(live)).not.toContain('Live-only')
    expect(attemptStatusLabel(live)).not.toContain('stat-eligible')
    expect(attemptStatusColor(live)).toBe('warning')
  })

  it('длительность есть только у физически завершённых попыток', () => {
    expect(attemptDurationMinutes(42, true)).toBe(42)
    expect(attemptDurationMinutes(42, false)).toBeNull()
    expect(attemptDurationMinutes(42, undefined)).toBeNull()
    expect(attemptDurationMinutes(null, true)).toBeNull()
  })

  it('подписывает режим назначения', () => {
    expect(assignmentModeLabel('trainer')).toBe('Тренажёр')
    expect(assignmentModeLabel('exam')).toBe('Проверочная')
    expect(assignmentModeLabel('simulation')).toBe('Станция КЕГЭ')
  })

  it('средняя длительность берёт все завершённые stat-eligible попытки, даже без балла', () => {
    const avg = averageStatEligibleFinishedDuration([
      { is_finished: true, stat_eligible: true, execution_time_minutes: 30 },
      { is_finished: true, stat_eligible: true, execution_time_minutes: 50 },
      { is_finished: true, stat_eligible: true, execution_time_minutes: null },
      { is_finished: false, is_draft: true, stat_eligible: true, execution_time_minutes: 90 },
      { is_finished: false, stat_eligible: false, execution_time_minutes: 40 },
      { is_finished: true, stat_eligible: false, execution_time_minutes: 10 }
    ])
    expect(avg).toBe(40)
    expect(averageStatEligibleFinishedDuration([])).toBeNull()
    expect(averageStatEligibleFinishedDuration([
      { is_finished: false, stat_eligible: true, execution_time_minutes: 10 }
    ])).toBeNull()
  })
})

describe('attemptStats: журналы и ДЗ', () => {
  it('trainer-черновик в журнале — учтённый балл, но не завершённая попытка', () => {
    const view = presentJournalResult({
      mode: 'trainer',
      finished: false,
      is_finished: false,
      is_draft: true,
      stat_eligible: true,
      is_live_only: false,
      score: 3
    })
    expect(view.label).toContain('Черновик тренажёра')
    expect(view.label).toContain('3')
    expect(view.color).toBe('info')
    expect(view.includeScore).toBe(true)
    expect(view.title).toContain('is_finished=false')
  })

  it('not_started в журнале подписывается как «Не начато», а не «Не завершён»', () => {
    const view = presentJournalResult({
      mode: 'exam',
      status: 'not_started',
      finished: false,
      is_finished: false,
      is_draft: false,
      stat_eligible: false,
      is_live_only: false,
      score: null
    })
    expect(view.label).toBe('Не начато')
    expect(view.title).toContain('не начата')
    expect(view.includeScore).toBe(false)
  })

  it('live-only exam/simulation в журнале не показывает балл', () => {
    const view = presentJournalResult({
      mode: 'simulation',
      finished: false,
      is_finished: false,
      is_draft: true,
      stat_eligible: false,
      is_live_only: true,
      score: 5
    })
    expect(view.label).toBe('Новая попытка, не в зачёте')
    expect(view.title).toBe('Незавершённая проверочная — не учитывается в статистике')
    expect(view.label).not.toContain('Live-only')
    expect(view.label).not.toContain('stat-eligible')
    expect(view.label).not.toContain('5')
    expect(view.includeScore).toBe(false)
  })

  it('ДЗ: trainer-черновик с выполненными заданиями — «Выполнено», live-only без выполнения — не сдано', () => {
    const draftDone = presentHomeworkStatus({
      mode: 'trainer',
      submitted: true,
      on_time: true,
      is_finished: false,
      is_draft: true,
      stat_eligible: true,
      is_live_only: false
    })
    expect(draftDone.submitted).toBe(true)
    expect(draftDone.label).toContain('Выполнено')
    expect(draftDone.label).toContain('черновик тренажёра')

    const draftProgress = presentHomeworkStatus({
      mode: 'trainer',
      submitted: false,
      is_finished: false,
      is_draft: true,
      stat_eligible: true,
      is_live_only: false
    })
    expect(draftProgress.submitted).toBe(false)
    expect(draftProgress.label).toContain('В работе')

    const liveOnly = presentHomeworkStatus({
      mode: 'exam',
      submitted: false,
      on_time: false,
      is_finished: false,
      is_draft: true,
      stat_eligible: false,
      is_live_only: true
    })
    expect(liveOnly.submitted).toBe(false)
    expect(liveOnly.label).toContain('не в зачёте')
    expect(liveOnly.label).not.toContain('Live-only')
    expect(liveOnly.label).not.toContain('stat-eligible')
    expect(liveOnly.label).not.toContain('Сдано')

    const finishedOnTime = presentHomeworkStatus({
      mode: 'exam',
      submitted: true,
      on_time: true,
      is_finished: true,
      stat_eligible: true,
      is_live_only: false
    })
    expect(finishedOnTime.submitted).toBe(true)
    expect(finishedOnTime.label).toBe('Сдано в срок')
  })

  it('регрессия: live-only при уже выполненном ДЗ не сбрасывает submitted', () => {
    const view = presentHomeworkStatus({
      mode: 'exam',
      submitted: true,
      on_time: true,
      is_finished: false,
      is_draft: true,
      stat_eligible: false,
      is_live_only: true
    })

    expect(view.submitted).toBe(true)
    expect(view.label).toBe('Выполнено · новая попытка, не в зачёте')
    expect(view.color).toBe('success')
    expect(view.title).toContain('выполнено ранее')
    expect(view.title).toContain('не засчитывается')
  })

  it('KPI «Сдано в срок» включает trainer-черновик и live-only с уже сданным ДЗ, но не опоздавшие', () => {
    const count = homeworkOnTimeCount([
      {
        mode: 'trainer',
        submitted: true,
        on_time: true,
        is_finished: false,
        is_draft: true,
        stat_eligible: true,
        is_live_only: false
      },
      {
        mode: 'exam',
        submitted: true,
        on_time: true,
        is_finished: true,
        stat_eligible: true,
        is_live_only: false
      },
      {
        mode: 'exam',
        submitted: true,
        on_time: false,
        is_finished: true,
        stat_eligible: true,
        is_live_only: false
      },
      {
        mode: 'simulation',
        submitted: false,
        on_time: false,
        is_finished: false,
        is_draft: true,
        stat_eligible: false,
        is_live_only: true
      },
      {
        mode: 'simulation',
        submitted: true,
        on_time: true,
        is_finished: false,
        is_draft: true,
        stat_eligible: false,
        is_live_only: true
      }
    ])
    expect(count).toBe(3)
  })
})

describe('attemptStats: счётчики попыток', () => {
  it('понимает оба имени счётчиков и собирает явную подпись', () => {
    expect(resolveAttemptCounts({
      finished_count: 2,
      draft_count: 1,
      live_count: 3,
      stat_eligible_count: 3
    })).toEqual({ finished: 2, trainerDrafts: 1, liveOnly: 3, statEligible: 3 })

    const caption = attemptCountsCaption({
      finished_attempts_count: 2,
      draft_attempts_count: 1,
      live_attempts_count: 3,
      stat_eligible_attempts_count: 3
    })
    expect(caption).toContain('завершено: 2')
    expect(caption).toContain('черновики тренажёра: 1')
    expect(caption).toContain('не в зачёте: 3')
    expect(caption).toContain('в статистике: 3')
    expect(caption).not.toContain('live-only')
    expect(caption).not.toContain('stat-eligible')

    expect(attemptCountsCaption({})).toBe('')
  })

  it('понимает finished_attempts из строки сводки по ученикам (AnalyticsStudentRow)', () => {
    expect(resolveAttemptCounts({
      finished_attempts: 4,
      draft_attempts_count: 2,
      live_attempts_count: 1,
      stat_eligible_attempts_count: 6
    })).toEqual({ finished: 4, trainerDrafts: 2, liveOnly: 1, statEligible: 6 })

    const caption = attemptCountsCaption({ finished_attempts: 4 })
    expect(caption).toContain('завершено: 4')
    expect(caption).not.toContain('завершено: —')
  })
})
