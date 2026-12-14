import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import AttemptReview from '../app/components/AttemptReview.vue'
import type { AttemptDetail } from '../app/types/api'

const stubs = {
  UCard: { template: '<div><slot name="header" /><slot /></div>' },
  UButton: { template: '<button><slot />{{ label }}</button>', props: ['label'] },
  UBadge: { template: '<span>{{ label }}</span>', props: ['label'] },
  UIcon: { template: '<i />' },
  TaskHtml: { template: '<div><slot /></div>', props: ['html'] },
  ReviewAnswerView: { template: '<div class="review-answer" />' },
  AnswerTable: { template: '<div class="answer-table" />' },
  AnswerExtended: { template: '<div class="answer-extended" />' }
}

function detail(withReview = true): AttemptDetail {
  return {
    attempt_id: 'attempt-1',
    assignment_id: 1,
    test_template_id: 1,
    is_finished: true,
    score: 1,
    test_score: 50,
    correct_answers: 0,
    total_tasks: 1,
    max_score: 2,
    answers_revealed: true,
    started_at: '2026-01-01T00:00:00Z',
    finished_at: null,
    tasks: [{
      task_id: 'task-1',
      order: 1,
      number: 1,
      part: 2,
      answer_type: 'extended',
      text: '<p>Задание</p>',
      key: null,
      user_answer: 'Ответ',
      is_correct: null,
      status: 'на_проверке',
      points: 1,
      max_points: 2,
      files: [],
      review: withReview
        ? {
            id: 'review-1',
            status: 'done',
            total_score: 1,
            criterion_scores: [{
              id: 'score-1',
              criterion_id: null,
              criterion_code: 'К1',
              criterion_title: 'Очень длинное название критерия',
              points: 1,
              max_points: 2
            }],
            annotations: [{
              id: 'annotation-1',
              quote: 'Цитата ответа',
              reason: 'Причина',
              comment: 'Комментарий',
              points_delta: 1,
              quote_stale: false
            }],
            comment: '<p>Общий комментарий</p>'
          }
        : null
    }]
  } as AttemptDetail
}

function mountReview(withReview = true) {
  return mount(AttemptReview, {
    props: { detail: detail(withReview) },
    global: { stubs }
  })
}

describe('AttemptReview layout', () => {
  it('places the review sidebar beside the answer and keeps one copy', () => {
    const wrapper = mountReview()
    const container = wrapper.find('.attempt-review-grid-container')
    const grid = wrapper.find('.attempt-review-grid')

    expect(container.exists()).toBe(true)
    expect(container.find('.attempt-review-grid').exists()).toBe(true)
    expect(container.find('.attempt-review-grid--with-review').exists()).toBe(true)
    expect(grid.element.parentElement).toBe(container.element)
    expect(grid.classes()).toContain('attempt-review-grid--with-review')
    expect(grid.classes()).not.toContain('@container')
    expect(wrapper.find('.attempt-review-sidebar').exists()).toBe(true)
    expect(wrapper.findAll('[aria-label="Проверка преподавателя"]')).toHaveLength(1)
  })

  it('keeps the sidebar after the answer in the narrow single-column layout', () => {
    const wrapper = mountReview()
    const grid = wrapper.find('.attempt-review-grid')
    const answer = grid.find('.review-answer')
    const sidebar = wrapper.find('.attempt-review-sidebar')

    expect(wrapper.find('.attempt-review-grid-container').classes()).toContain('attempt-review-grid-container')
    expect(answer.element.compareDocumentPosition(sidebar.element) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it('does not render a review panel without an active review', () => {
    const wrapper = mountReview(false)

    expect(wrapper.find('.attempt-review-sidebar').exists()).toBe(false)
    expect(wrapper.find('.attempt-review-grid-container').exists()).toBe(true)
    expect(wrapper.find('.attempt-review-grid').classes()).not.toContain('attempt-review-grid--with-review')
  })

  it('preserves click and keyboard annotation interactions', async () => {
    const wrapper = mountReview()
    const annotation = wrapper.find('[data-comment-id="annotation-1"]')

    await annotation.trigger('click')
    expect(annotation.attributes('aria-pressed')).toBe('true')
    expect(annotation.classes()).toContain('bg-yellow-400/20')

    await annotation.trigger('keydown', { key: 'Enter' })
    expect(annotation.attributes('aria-pressed')).toBe('false')
  })
})
