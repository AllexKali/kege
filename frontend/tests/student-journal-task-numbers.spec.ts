import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

import { mount } from '@vue/test-utils'

import StudentJournalTaskNumbers from '../app/components/StudentJournalTaskNumbers.vue'
import type { StudentJournalTaskNumber } from '../app/types/api'

function task(overrides: Partial<StudentJournalTaskNumber> = {}): StudentJournalTaskNumber {
  return {
    number: 1,
    solved: 0,
    correct: 0,
    total: 0,
    correct_share: 0,
    pending_count: 0,
    ...overrides
  }
}

describe('номера заданий журнала', () => {
  it('рендерит строку только с pending (total=0, pending_count=1) и не добавляет его в graded', () => {
    const wrapper = mount(StudentJournalTaskNumbers, {
      props: { tasks: [task({ number: 5, pending_count: 1 })] }
    })

    const text = wrapper.text()
    expect(text).toContain('№5')
    expect(text).toContain('верно 0 из 0 (решено 0)')
    expect(text).toContain('0%')
    expect(text).toContain('На проверке: 1')
  })

  it('показывает pending отдельно от верных/всего и скрывает его при нуле', () => {
    const wrapper = mount(StudentJournalTaskNumbers, {
      props: {
        tasks: [
          task({ number: 2, total: 2, solved: 2, correct: 1, correct_share: 0.5, pending_count: 2 }),
          task({ number: 3, total: 1, solved: 1, correct: 1, correct_share: 1, pending_count: 0 })
        ]
      }
    })

    const cards = wrapper.findAll('.rounded-lg')
    expect(cards).toHaveLength(2)
    expect(cards[0]!.text()).toContain('верно 1 из 2 (решено 2)')
    expect(cards[0]!.text()).toContain('50%')
    expect(cards[0]!.text()).toContain('На проверке: 2')
    expect(cards[1]!.text()).not.toContain('На проверке')
  })

  it('старый снимок без pending_count не падает и не показывает блок «На проверке»', () => {
    const legacy = task({ number: 4, total: 2, solved: 1, correct: 1, correct_share: 0.5 })
    delete legacy.pending_count

    const wrapper = mount(StudentJournalTaskNumbers, {
      props: { tasks: [legacy] }
    })

    const text = wrapper.text()
    expect(text).toContain('№4')
    expect(text).toContain('верно 1 из 2 (решено 1)')
    expect(text).toContain('50%')
    expect(text).not.toContain('На проверке')
  })

  it('в публичном отчёте блок номеров заданий закрыт видимостью раздела', () => {
    const source = readFileSync(resolve(process.cwd(), 'app/pages/report/[token].vue'), 'utf8')
    const matches = source.match(/<UCard v-if="report\.visibility\.task_numbers && report\.task_numbers">[\s\S]*?<StudentJournalTaskNumbers :tasks="report\.task_numbers" \/>[\s\S]*?<\/UCard>/g)
    expect(matches).toHaveLength(1)
    expect(source.match(/<StudentJournalTaskNumbers/g)).toHaveLength(1)
    expect(source).toContain('Доля верных от проверенных заданий номера; задания на проверке учитываются отдельно.')
    expect(source).not.toContain('всех встреченных заданий номера')
  })
})
