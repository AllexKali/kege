// Тесты компонентов-виджетов Части 1 (app/components/Answer*.vue).
import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import AnswerMatching from '../app/components/AnswerMatching.vue'
import AnswerMultiSelect from '../app/components/AnswerMultiSelect.vue'
import AnswerSequenceOrder from '../app/components/AnswerSequenceOrder.vue'
import AnswerShortText from '../app/components/AnswerShortText.vue'
import AnswerWidget from '../app/components/AnswerWidget.vue'

const MATCHING_SPEC = {
  rows: ['А', 'Б'],
  options: ['1. Иван', '2. Пётр', '3. Анна'],
  key: '23'
}

function lastEmitted(wrapper: ReturnType<typeof mount>): unknown {
  const events = wrapper.emitted('update:modelValue')
  return events ? events[events.length - 1][0] : undefined
}

describe('AnswerMatching', () => {
  it('рисует по списку на каждую строку', () => {
    const wrapper = mount(AnswerMatching, { props: { modelValue: '', spec: MATCHING_SPEC } })
    expect(wrapper.findAll('select')).toHaveLength(2)
    expect(wrapper.text()).toContain('А')
  })

  it('собирает ответ «позиция в позицию»', async () => {
    const wrapper = mount(AnswerMatching, { props: { modelValue: '', spec: MATCHING_SPEC } })

    await wrapper.findAll('select')[0].setValue('2')
    expect(lastEmitted(wrapper)).toBe('2')

    await wrapper.setProps({ modelValue: '2' })
    await wrapper.findAll('select')[1].setValue('3')
    expect(lastEmitted(wrapper)).toBe('23')
  })

  it('работает с cells (таблица с пропусками)', () => {
    const wrapper = mount(AnswerMatching, {
      props: { modelValue: '', spec: { cells: ['1', '2', '3'], options: ['a', 'b'] } }
    })
    expect(wrapper.findAll('select')).toHaveLength(3)
  })

  it('блокирует ввод в readonly', () => {
    const wrapper = mount(AnswerMatching, {
      props: { modelValue: '', spec: MATCHING_SPEC, readonly: true }
    })
    wrapper.findAll('select').forEach(select => expect(select.attributes('disabled')).toBeDefined())
  })
})

describe('AnswerSequenceOrder', () => {
  const spec = { items: ['А', 'Б', 'В'] }

  it('по умолчанию показывает естественный порядок', () => {
    const wrapper = mount(AnswerSequenceOrder, { props: { modelValue: '', spec } })
    expect(wrapper.findAll('li')).toHaveLength(3)
    expect(wrapper.text()).toContain('А')
  })

  it('эмитит перестановку при перемещении вниз', async () => {
    const wrapper = mount(AnswerSequenceOrder, { props: { modelValue: '', spec } })
    // Кнопки: [поднять А, опустить А, поднять Б, ...]; опускаем первый элемент.
    await wrapper.findAll('button')[1].trigger('click')
    expect(lastEmitted(wrapper)).toBe('213')
  })

  it('восстанавливает порядок из строки ответа', () => {
    const wrapper = mount(AnswerSequenceOrder, { props: { modelValue: '312', spec } })
    const labels = wrapper.findAll('li').map(li => li.text())
    expect(labels[0]).toContain('В')
    expect(labels[1]).toContain('А')
    expect(labels[2]).toContain('Б')
  })
})

describe('AnswerMultiSelect', () => {
  const spec = { options: ['А', 'Б', 'В', 'Г'] }

  it('эмитит цифры отмеченных вариантов', async () => {
    const wrapper = mount(AnswerMultiSelect, { props: { modelValue: '', spec } })
    await wrapper.findAll('input[type="checkbox"]')[0].setValue(true)
    expect(lastEmitted(wrapper)).toBe('1')
  })

  it('добавляет вариант к уже выбранным', async () => {
    const wrapper = mount(AnswerMultiSelect, { props: { modelValue: '1', spec } })
    await wrapper.findAll('input[type="checkbox"]')[3].setValue(true)
    expect(lastEmitted(wrapper)).toBe('14')
  })

  it('снимает выбор повторным кликом', async () => {
    const wrapper = mount(AnswerMultiSelect, { props: { modelValue: '13', spec } })
    await wrapper.findAll('input[type="checkbox"]')[2].setValue(false)
    expect(lastEmitted(wrapper)).toBe('1')
  })
})

describe('AnswerShortText', () => {
  it('эмитит введённый текст', async () => {
    const wrapper = mount(AnswerShortText, { props: { modelValue: '' } })
    await wrapper.find('input').setValue('Иван')
    expect(lastEmitted(wrapper)).toBe('Иван')
  })
})

describe('AnswerWidget — диспетчер по типу ответа', () => {
  const components = { AnswerMatching, AnswerSequenceOrder, AnswerMultiSelect, AnswerShortText }

  it('matching → AnswerMatching', () => {
    const wrapper = mount(AnswerWidget, {
      props: { modelValue: '', answerType: 'matching', spec: MATCHING_SPEC },
      global: { components }
    })
    expect(wrapper.findComponent(AnswerMatching).exists()).toBe(true)
  })

  it('gap_table → AnswerMatching', () => {
    const wrapper = mount(AnswerWidget, {
      props: { modelValue: '', answerType: 'gap_table', spec: { cells: ['1'], options: ['a'] } },
      global: { components }
    })
    expect(wrapper.findComponent(AnswerMatching).exists()).toBe(true)
  })

  it('sequence_order → AnswerSequenceOrder', () => {
    const wrapper = mount(AnswerWidget, {
      props: { modelValue: '', answerType: 'sequence_order', spec: { items: ['А'] } },
      global: { components }
    })
    expect(wrapper.findComponent(AnswerSequenceOrder).exists()).toBe(true)
  })

  it('multi_select → AnswerMultiSelect', () => {
    const wrapper = mount(AnswerWidget, {
      props: { modelValue: '', answerType: 'multi_select', spec: { options: ['a'] } },
      global: { components }
    })
    expect(wrapper.findComponent(AnswerMultiSelect).exists()).toBe(true)
  })

  it('short_text и неизвестный тип → ввод строки', () => {
    const wrapper = mount(AnswerWidget, {
      props: { modelValue: '', answerType: 'short_text' },
      global: { components }
    })
    expect(wrapper.findComponent(AnswerShortText).exists()).toBe(true)
  })

  it('пробрасывает событие обновления наружу', async () => {
    const wrapper = mount(AnswerWidget, {
      props: { modelValue: '', answerType: 'multi_select', spec: { options: ['a', 'b'] } },
      global: { components }
    })
    await wrapper.find('input[type="checkbox"]').setValue(true)
    expect(lastEmitted(wrapper)).toBe('1')
  })
})
