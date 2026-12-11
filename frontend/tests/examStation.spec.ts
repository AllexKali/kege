// Тесты станции КЕГЭ: бланк регистрации, инструкция, подтверждение,
// активация и итоговая таблица результатов.
import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import ExamRegistration from '../app/components/exam/ExamRegistration.vue'
import ExamScoreTable from '../app/components/exam/ExamScoreTable.vue'
import type { AttemptDetail, AttemptResult, AttemptTaskDetail } from '../app/types/api'

const KIM = '7770000000'
const BLANK = '1234567890123'
const INSTRUCTION_PAGES = 8

async function fillBlank(wrapper: ReturnType<typeof mount>): Promise<void> {
  await wrapper.find('.blank-small').setValue('1')
  const medium = wrapper.findAll('.blank-medium')
  await medium[0].setValue('234567')
  await medium[1].setValue('890123')
}

async function reachConfirmation(wrapper: ReturnType<typeof mount>): Promise<void> {
  await fillBlank(wrapper)
  await wrapper.find('.next').trigger('click')
  for (let page = 1; page < INSTRUCTION_PAGES; page += 1) {
    await wrapper.find('.instruction-arrow--right').trigger('click')
  }
  await wrapper.find('.next').trigger('click')
}

describe('ExamRegistration', () => {
  it('не показывает «Далее», пока не введены все 13 цифр бланка', async () => {
    const wrapper = mount(ExamRegistration, { props: { kimNumber: KIM } })

    expect(wrapper.find('.next').exists()).toBe(false)
    await wrapper.find('.blank-small').setValue('1')
    expect(wrapper.find('.next').exists()).toBe(false)

    await fillBlank(wrapper)
    expect(wrapper.find('.next').exists()).toBe(true)
  })

  it('проводит по инструкции, подтверждает бланк и КИМ', async () => {
    const wrapper = mount(ExamRegistration, { props: { kimNumber: KIM } })
    await fillBlank(wrapper)
    await wrapper.find('.next').trigger('click')

    expect(wrapper.text()).toContain('Страница 1 из 8')
    expect(wrapper.text()).toContain('Общие сведения')

    await wrapper.find('.instruction-arrow--right').trigger('click')
    expect(wrapper.text()).toContain('Страница 2 из 8')

    await wrapper.find('.instruction-arrow--left').trigger('click')
    expect(wrapper.text()).toContain('Страница 1 из 8')

    for (let page = 1; page < INSTRUCTION_PAGES; page += 1) {
      await wrapper.find('.instruction-arrow--right').trigger('click')
    }
    expect(wrapper.text()).toContain(`Страница ${INSTRUCTION_PAGES} из ${INSTRUCTION_PAGES}`)
    await wrapper.find('.next').trigger('click')

    expect(wrapper.text()).toContain('БЛАНК РЕГИСТРАЦИИ')
    expect(wrapper.text()).toContain('НОМЕР КИМ')
    const inputs = wrapper.findAll('.data-form input')
    expect((inputs[0].element as HTMLInputElement).value).toBe('1')
    expect((inputs[1].element as HTMLInputElement).value).toBe('234567')
    expect((inputs[2].element as HTMLInputElement).value).toBe('890123')
    // КИМ разбит 4/3/3.
    expect((inputs[3].element as HTMLInputElement).value).toBe('7770')
    expect((inputs[4].element as HTMLInputElement).value).toBe('000')
    expect((inputs[5].element as HTMLInputElement).value).toBe('000')
  })

  it('не пускает без верного кода активации и сообщает код подсказкой', async () => {
    const wrapper = mount(ExamRegistration, { props: { kimNumber: KIM } })
    await reachConfirmation(wrapper)
    await wrapper.find('.correct-btn').trigger('click')

    expect(wrapper.text()).toContain('Активация экзамена')
    await wrapper.find('.activation-help').trigger('click')
    expect(wrapper.text()).toContain('1597')

    const input = wrapper.find('#activation-input')
    await input.setValue('1111')
    await wrapper.find('.actn-btn').trigger('click')
    expect(wrapper.find('.stage-error').text()).toContain('Неверный код активации')
    expect(wrapper.emitted('started')).toBeUndefined()

    await input.setValue('1597')
    await wrapper.find('.actn-btn').trigger('click')
    expect(wrapper.emitted('started')).toEqual([[{ blankNumber: BLANK }]])
  })

  it('возвращает к вводу бланка по кнопке «Изменить»', async () => {
    const wrapper = mount(ExamRegistration, { props: { kimNumber: KIM } })
    await reachConfirmation(wrapper)

    await wrapper.findAll('.edit-btn')[0].trigger('click')
    expect(wrapper.find('.blank-small').exists()).toBe(true)
    expect(wrapper.text()).toContain('Введите номер вашего бланка регистрации')

    // После исправления инструкция уже не показывается — сразу подтверждение.
    await fillBlank(wrapper)
    await wrapper.find('.next').trigger('click')
    expect(wrapper.text()).toContain('БЛАНК РЕГИСТРАЦИИ')
    expect(wrapper.text()).toContain('НОМЕР КИМ')
  })
})

function task(overrides: Partial<AttemptTaskDetail>): AttemptTaskDetail {
  return {
    task_id: 'task-1',
    order: 1,
    number: 1,
    text: '<p>Задание</p>',
    key: '99',
    user_answer: '42',
    is_correct: true,
    status: 'correct',
    points: 1,
    max_points: 1,
    files: [],
    ...overrides
  }
}

const RESULT: AttemptResult = {
  message: 'Ответы отправлены',
  attempt_id: 'attempt-1',
  correct_answers: 1,
  total_tasks: 2,
  score: 1,
  max_score: 2,
  test_score: 45,
  finished_at: '2026-06-01T10:00:00'
}

const DETAIL: AttemptDetail = {
  attempt_id: 'attempt-1',
  assignment_id: 7,
  test_template_id: 3,
  is_finished: true,
  score: 1,
  test_score: 45,
  correct_answers: 1,
  total_tasks: 2,
  max_score: 2,
  answers_revealed: true,
  started_at: '2026-06-01T06:00:00',
  finished_at: '2026-06-01T10:00:00',
  tasks: [
    task({ task_id: 'task-1', order: 1, number: 1 }),
    task({
      task_id: 'task-2',
      order: 2,
      number: 2,
      key: null,
      user_answer: 'развёрнутый ответ',
      is_correct: null,
      status: 'на_проверке',
      points: null,
      max_points: 1
    })
  ]
}

describe('ExamScoreTable', () => {
  it('показывает первичный и тестовый баллы и строки заданий', () => {
    const wrapper = mount(ExamScoreTable, {
      props: {
        result: RESULT,
        detail: DETAIL,
        kimNumber: '7770 000 000',
        blankNumber: '1 234567 890123'
      }
    })

    expect(wrapper.text()).toContain('45/100')
    expect(wrapper.text()).toContain('Первичный балл: 1/2')
    expect(wrapper.text()).toContain('Дано ответов')
    expect(wrapper.find('.status-correct').exists()).toBe(true)
    expect(wrapper.find('.status-pending').exists()).toBe(true)
    expect(wrapper.text()).toContain('7770 000 000')
    expect(wrapper.text()).toContain('1 234567 890123')
  })

  it('скрывает правильные ответы при showAnswers=false', () => {
    const wrapper = mount(ExamScoreTable, {
      props: { result: RESULT, detail: DETAIL, showAnswers: false }
    })
    expect(wrapper.text()).toContain('Ответ скрыт')
    expect(wrapper.text()).not.toContain('99')
  })

  it('отдаёт событие выхода', async () => {
    const wrapper = mount(ExamScoreTable, {
      props: { result: RESULT, detail: DETAIL }
    })
    await wrapper.find('.exit-btn').trigger('click')
    expect(wrapper.emitted('exit')).toHaveLength(1)
  })
})
