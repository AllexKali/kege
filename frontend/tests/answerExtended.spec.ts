// Тесты виджетов Части 2: `AnswerExtended.vue` и `AnswerPlanEditor.vue`.
import { mount } from '@vue/test-utils'
import { defineComponent, h } from 'vue'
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

/**
 * Rich-редактор подменяем: TipTap и Nuxt-рантайм в тестах не поднимаем,
 * важны разметка подполей и передача значения наверх.
 */
const RichTextEditorStub = defineComponent({
  name: 'TinyRichEditor',
  props: {
    modelValue: { type: String, default: '' },
    maxLength: { type: Number, default: undefined },
    placeholder: { type: String, default: undefined },
    ariaLabel: { type: String, default: undefined },
    compact: { type: Boolean, default: false }
  },
  emits: ['update:modelValue'],
  render: () => h('div', { class: 'rich-text-editor-stub' })
})

/** HTML в режиме просмотра рисует `TaskHtml` (в тестах — заглушка). */
const TaskHtmlStub = defineComponent({
  name: 'TaskHtml',
  props: { html: { type: String, default: '' } },
  render: () => h('span', { class: 'task-html-stub' })
})

function mountExtended(props: Record<string, unknown>) {
  return mount(AnswerExtended, {
    props,
    global: {
      stubs: {
        TinyRichEditor: RichTextEditorStub,
        TaskHtml: TaskHtmlStub
      }
    }
  })
}

function lastEmitted(wrapper: ReturnType<typeof mount>): unknown {
  const events = wrapper.emitted('update:modelValue')
  return events ? events[events.length - 1][0] : undefined
}

describe('AnswerExtended', () => {
  it('рисует по элементу на каждое подполе', () => {
    const wrapper = mountExtended({ modelValue: {}, spec: SPEC })
    expect(wrapper.findAllComponents(RichTextEditorStub)).toHaveLength(1)
    expect(wrapper.text()).toContain('Обоснование')
    expect(wrapper.text()).toContain('Примеры')
    expect(wrapper.text()).toContain('План')
  })

  it('эмитит структурированное значение при вводе текста', async () => {
    const wrapper = mountExtended({ modelValue: {}, spec: SPEC })
    wrapper.findComponent(RichTextEditorStub).vm.$emit('update:modelValue', '<p>Потому что</p>')
    await wrapper.vm.$nextTick()
    const emitted = lastEmitted(wrapper) as Record<string, unknown>
    expect(emitted['Обоснование']).toBe('<p>Потому что</p>')
    expect(emitted['Примеры']).toEqual([])
    expect(emitted['План']).toEqual([])
  })

  it('добавляет и удаляет элементы списка', async () => {
    const wrapper = mountExtended({ modelValue: { Примеры: ['раз'] }, spec: SPEC })
    const addButton = wrapper.findAll('button').find(button => button.text().includes('+ добавить'))
    expect(addButton).toBeTruthy()
    await addButton!.trigger('click')
    const emitted = lastEmitted(wrapper) as Record<string, unknown>
    expect(emitted['Примеры']).toEqual(['раз', ''])
  })

  it('в режиме readonly не показывает кнопок добавления', () => {
    const wrapper = mountExtended({ modelValue: {}, spec: SPEC, readonly: true })
    expect(wrapper.findAll('button')).toHaveLength(0)
  })

  it('в режиме readonly рисует HTML ответа через TaskHtml', () => {
    const wrapper = mountExtended({
      modelValue: { Обоснование: '<p>Есть текст</p>' },
      spec: SPEC,
      readonly: true
    })
    expect(wrapper.findAllComponents(TaskHtmlStub)).toHaveLength(1)
    expect(wrapper.findAll('textarea')).toHaveLength(0)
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
