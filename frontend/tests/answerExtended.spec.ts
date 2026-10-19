// Тесты виджетов Части 2: `AnswerExtended.vue` и `AnswerPlanEditor.vue`.
import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import AnswerExtended from '../app/components/AnswerExtended.vue'
import AnswerPlanEditor from '../app/components/AnswerPlanEditor.vue'

const SPEC = {
  fields: [
    { label: 'Обоснование', type: 'text', max_length: 200 },
    { label: 'Примеры', type: 'list' },
    { label: 'План', type: 'tree' }
  ]
}

function lastEmitted(wrapper: ReturnType<typeof mount>): unknown {
  const events = wrapper.emitted('update:modelValue')
  return events ? events[events.length - 1][0] : undefined
}

describe('AnswerExtended', () => {
  it('рисует по элементу на каждое подполе', () => {
    const wrapper = mount(AnswerExtended, { props: { modelValue: {}, spec: SPEC } })
    expect(wrapper.findAll('textarea').length).toBeGreaterThanOrEqual(1)
    expect(wrapper.text()).toContain('Обоснование')
    expect(wrapper.text()).toContain('Примеры')
    expect(wrapper.text()).toContain('План')
  })

  it('эмитит структурированное значение при вводе текста', async () => {
    const wrapper = mount(AnswerExtended, { props: { modelValue: {}, spec: SPEC } })
    await wrapper.find('textarea').setValue('Потому что')
    const emitted = lastEmitted(wrapper) as Record<string, unknown>
    expect(emitted['Обоснование']).toBe('Потому что')
  })

  it('добавляет и удаляет элементы списка', async () => {
    const wrapper = mount(AnswerExtended, { props: { modelValue: { Примеры: ['раз'] }, spec: SPEC } })
    const addButton = wrapper.findAll('button').find(button => button.text().includes('+ добавить'))
    expect(addButton).toBeTruthy()
    await addButton!.trigger('click')
    const emitted = lastEmitted(wrapper) as Record<string, unknown>
    expect(emitted['Примеры']).toEqual(['раз', ''])
  })

  it('в режиме readonly не показывает кнопок добавления', () => {
    const wrapper = mount(AnswerExtended, { props: { modelValue: {}, spec: SPEC, readonly: true } })
    expect(wrapper.findAll('button')).toHaveLength(0)
  })
})

describe('AnswerPlanEditor', () => {
  it('показывает счётчики пунктов и подпунктов', () => {
    const wrapper = mount(AnswerPlanEditor, {
      props: { modelValue: [{ text: 'A', children: [{ text: 'a1' }] }] }
    })
    expect(wrapper.text()).toContain('Пунктов: 1')
    expect(wrapper.text()).toContain('подпунктов: 1')
  })

  it('добавляет пункт плана', async () => {
    const wrapper = mount(AnswerPlanEditor, { props: { modelValue: [] } })
    const addButton = wrapper.findAll('button').find(button => button.text().includes('пункт плана'))
    await addButton!.trigger('click')
    expect(lastEmitted(wrapper)).toEqual([{ text: '', children: [] }])
  })

  it('меняет текст пункта', async () => {
    const wrapper = mount(AnswerPlanEditor, { props: { modelValue: [{ text: '', children: [] }] } })
    await wrapper.find('input').setValue('Новый пункт')
    expect(lastEmitted(wrapper)).toEqual([{ text: 'Новый пункт', children: [] }])
  })

  it('добавляет подпункт к пункту', async () => {
    const wrapper = mount(AnswerPlanEditor, { props: { modelValue: [{ text: 'A', children: [] }] } })
    const addSub = wrapper.findAll('button').find(button => button.text().includes('+ подпункт'))
    await addSub!.trigger('click')
    expect(lastEmitted(wrapper)).toEqual([{ text: 'A', children: [{ text: '' }] }])
  })

  it('переносит пункт вверх', async () => {
    const wrapper = mount(AnswerPlanEditor, {
      props: { modelValue: [{ text: 'A', children: [] }, { text: 'B', children: [] }] }
    })
    await wrapper.find('button[aria-label="Поднять пункт 2"]').trigger('click')
    expect(lastEmitted(wrapper)).toEqual([
      { text: 'B', children: [] },
      { text: 'A', children: [] }
    ])
  })

  it('в режиме readonly скрывает кнопки управления', () => {
    const wrapper = mount(AnswerPlanEditor, { props: { modelValue: [], readonly: true } })
    expect(wrapper.findAll('button')).toHaveLength(0)
  })
})
