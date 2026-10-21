// Тесты rich-редактора на TinyMCE (`components/TinyRichEditor.vue`).
//
// Проверяем две вещи:
// 1) без ключа Cloud (NUXT_PUBLIC_TINYMCE_API_KEY) редактор не запускается,
//    но условие не пропадает — оно показано как HTML в запасном поле;
// 2) с ключом SDK TinyMCE подключается с CDN по правильному адресу.
import { mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import TinyRichEditor from '../app/components/TinyRichEditor.vue'

/** Ключ Cloud в тестах: пустой — «редактор без ключа», задан — обычный режим. */
const state = { apiKey: '' }

/** Nuxt-автоимпорты в тестах не поднимаем — подменяем их заглушками. */
function stubNuxtGlobals(): void {
  vi.stubGlobal('useRuntimeConfig', () => ({
    public: { apiBase: 'http://localhost:8000', tinymceApiKey: state.apiKey }
  }))
  vi.stubGlobal('useState', (_key: string, init?: () => unknown) => ({
    value: init ? init() : null
  }))
  vi.stubGlobal('useConstructorApi', () => ({
    uploadMedia: vi.fn()
  }))
  vi.stubGlobal('$fetch', vi.fn())
}

beforeEach(() => {
  state.apiKey = ''
  stubNuxtGlobals()
})

afterEach(() => {
  vi.unstubAllGlobals()
  document.head.innerHTML = ''
})

describe('TinyRichEditor', () => {
  it('без ключа показывает ошибку и не запускает редактор', async () => {
    const wrapper = mount(TinyRichEditor, { props: { modelValue: '' } })
    await wrapper.vm.$nextTick()

    expect(wrapper.text()).toContain('Не задан ключ TinyMCE')
    expect(document.head.querySelector('script[src*="cdn.tiny.cloud"]')).toBeNull()
  })

  it('без ключа показывает условие как HTML в запасном поле', async () => {
    const wrapper = mount(TinyRichEditor, {
      props: { modelValue: '<p>Условие <strong>задания</strong></p>' }
    })
    await wrapper.vm.$nextTick()

    const textarea = wrapper.find('textarea')
    expect(textarea.exists()).toBe(true)
    expect((textarea.element as HTMLTextAreaElement).value).toBe('<p>Условие <strong>задания</strong></p>')
  })

  it('правка в запасном поле сохраняет значение', async () => {
    const wrapper = mount(TinyRichEditor, { props: { modelValue: '<p>Было</p>' } })
    await wrapper.vm.$nextTick()

    await wrapper.find('textarea').setValue('<p>Стало</p>')
    expect(wrapper.emitted('update:modelValue')?.at(-1)).toEqual(['<p>Стало</p>'])
  })

  it('с ключом подключает SDK TinyMCE с CDN', async () => {
    state.apiKey = 'test-api-key'
    // happy-dom не грузит внешние скрипты — перехватываем добавление тега.
    const added: HTMLScriptElement[] = []
    const spy = vi.spyOn(document.head, 'appendChild').mockImplementation((node) => {
      added.push(node as HTMLScriptElement)
      return node
    })

    const wrapper = mount(TinyRichEditor, { props: { modelValue: '' } })
    await wrapper.vm.$nextTick()

    expect(added).toHaveLength(1)
    expect(added[0].src).toContain('/1/test-api-key/')
    expect(added[0].src).toContain('/tinymce/')
    // Ошибки нет — редактор запускается.
    expect(wrapper.text()).not.toContain('Не задан ключ TinyMCE')
    spy.mockRestore()
  })
})
