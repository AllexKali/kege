// Тесты rich-редактора на TinyMCE (`components/TinyRichEditor.vue`).
//
// Проверяем две вещи:
// 1) SDK подключается со своего домена (`/tinymce/tinymce.min.js`), без CDN
//    и без API-ключа — редактор работает офлайн и на любой машине;
// 2) если SDK не загрузился, условие не пропадает — оно показано как HTML
//    в запасном поле, а «Повторить» пробует загрузку ещё раз.
import { mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import TinyRichEditor from '../app/components/TinyRichEditor.vue'

/** Nuxt-автоимпорты в тестах не поднимаем — подменяем их заглушками. */
function stubNuxtGlobals(): void {
  vi.stubGlobal('useRuntimeConfig', () => ({
    app: { baseURL: '/' },
    public: { apiBase: 'http://localhost:8000' }
  }))
  vi.stubGlobal('useState', (_key: string, init?: () => unknown) => ({
    value: init ? init() : null
  }))
  vi.stubGlobal('useConstructorApi', () => ({
    uploadMedia: vi.fn()
  }))
  vi.stubGlobal('$fetch', vi.fn())
}

/** happy-dom не грузит скрипты — перехватываем добавление тега в `<head>`. */
function interceptScripts(): HTMLScriptElement[] {
  const added: HTMLScriptElement[] = []
  vi.spyOn(document.head, 'appendChild').mockImplementation((node) => {
    added.push(node as HTMLScriptElement)
    return node
  })
  return added
}

/** Мини-двойник TinyMCE: запоминает настройки и подменяет содержимое. */
interface FakeEditorOptions {
  toolbar: string
  content_css: string[]
  setup: (editor: FakeEditor) => void
}

interface FakeEditor {
  id: string
  getContent: () => string
  setContent: (html: string) => void
  getBody: () => HTMLElement
  getDoc: () => Document
  insertContent: () => void
  focus: () => void
  nodeChanged: () => void
  isDirty: () => boolean
  undoManager: { transact: (callback: () => void) => void }
  selection: { getRng: () => Range, setRng: () => void }
  ui: { registry: { addButton: (name: string) => void } }
  on: (event: string, handler: () => void) => void
  mode: { set: () => void }
}

function stubTinyMce(): {
  html: string
  options: FakeEditorOptions | null
  buttons: string[]
  fire: (event: string) => void
} {
  const state = {
    html: '',
    options: null as FakeEditorOptions | null,
    buttons: [] as string[],
    handlers: {} as Record<string, () => void>,
    fire(event: string) {
      state.handlers[event]?.()
    }
  }
  const body = document.createElement('div')
  const editor: FakeEditor = {
    id: 'fake-editor',
    getContent: () => state.html,
    setContent: (html) => {
      state.html = html
    },
    getBody: () => body,
    getDoc: () => document,
    insertContent: () => {},
    focus: () => {},
    nodeChanged: () => {},
    isDirty: () => false,
    undoManager: { transact: callback => callback() },
    selection: { getRng: () => document.createRange(), setRng: () => {} },
    ui: { registry: { addButton: name => state.buttons.push(name) } },
    on: (event, handler) => {
      state.handlers[event] = handler
    },
    mode: { set: () => {} }
  }
  vi.stubGlobal('tinymce', {
    init: (options: FakeEditorOptions) => {
      state.options = options
      options.setup(editor)
    }
  })
  return state
}

/** Даёт отработать промисам загрузки SDK и перерисовать компонент. */
async function flush(wrapper: { vm: { $nextTick: () => Promise<void> } }): Promise<void> {
  await Promise.resolve()
  await Promise.resolve()
  await wrapper.vm.$nextTick()
}

beforeEach(() => {
  stubNuxtGlobals()
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  document.head.innerHTML = ''
})

describe('TinyRichEditor', () => {
  it('подключает SDK со своего домена, без CDN и ключа', async () => {
    const added = interceptScripts()
    const wrapper = mount(TinyRichEditor, { props: { modelValue: '' } })
    await flush(wrapper)

    expect(added).toHaveLength(1)
    expect(added[0].src).toContain('/tinymce/tinymce.min.js')
    expect(added[0].src).not.toContain('cdn.tiny.cloud')
    expect(wrapper.text()).not.toContain('Не удалось загрузить TinyMCE')
  })

  it('при ошибке загрузки SDK показывает условие как HTML в запасном поле', async () => {
    const added = interceptScripts()
    const wrapper = mount(TinyRichEditor, {
      props: { modelValue: '<p>Условие <strong>задания</strong></p>' }
    })
    await flush(wrapper)

    added[0].onerror?.(new Event('error'))
    await flush(wrapper)

    expect(wrapper.text()).toContain('Не удалось загрузить TinyMCE')
    const textarea = wrapper.find('textarea')
    expect(textarea.exists()).toBe(true)
    expect((textarea.element as HTMLTextAreaElement).value).toBe('<p>Условие <strong>задания</strong></p>')
  })

  it('правка в запасном поле сохраняет значение', async () => {
    const added = interceptScripts()
    const wrapper = mount(TinyRichEditor, { props: { modelValue: '<p>Было</p>' } })
    await flush(wrapper)

    added[0].onerror?.(new Event('error'))
    await flush(wrapper)

    await wrapper.find('textarea').setValue('<p>Стало</p>')
    expect(wrapper.emitted('update:modelValue')?.at(-1)).toEqual(['<p>Стало</p>'])
  })

  it('«Повторить» заново подключает локальный SDK', async () => {
    const added = interceptScripts()
    const wrapper = mount(TinyRichEditor, { props: { modelValue: '' } })
    await flush(wrapper)

    added[0].onerror?.(new Event('error'))
    await flush(wrapper)
    expect(wrapper.text()).toContain('Не удалось загрузить TinyMCE')

    const retry = wrapper.findAll('button').find(button => button.text().includes('Повторить'))
    expect(retry).toBeTruthy()
    await retry!.trigger('click')
    await flush(wrapper)

    expect(wrapper.text()).not.toContain('Не удалось загрузить TinyMCE')
    expect(added.length).toBeGreaterThanOrEqual(2)
    expect(added.at(-1)!.src).toContain('/tinymce/tinymce.min.js')
  })

  it('добавляет кнопку формулы и хранит формулы как LaTeX', async () => {
    const state = stubTinyMce()
    const wrapper = mount(TinyRichEditor, { props: { modelValue: '<p>Дано \\(x^2\\)</p>' } })
    await flush(wrapper)

    // Кнопка «∑» есть на панели, а KaTeX подключён к содержимому
    // (в том числе в окне «Просмотр»).
    expect(state.options?.toolbar).toContain('kege_math')
    expect(state.buttons).toContain('kege_math')
    expect(state.options?.content_css).toContain('/katex/katex.min.css')
    expect(state.options?.content_css).toContain('default')

    // При инициализации формула показывается отрендеренной...
    state.fire('init')
    await flush(wrapper)
    expect(state.html).toContain('math-formula')
    expect(state.html).not.toContain('\\(')

    // ...а в модель уходит исходный LaTeX.
    state.fire('change')
    expect(wrapper.emitted('update:modelValue')?.at(-1)).toEqual(['<p>Дано \\(x^2\\)</p>'])
  })

  it('добавляет кнопку формулы и в компактную панель ответов', async () => {
    const state = stubTinyMce()
    const wrapper = mount(TinyRichEditor, { props: { modelValue: '', compact: true } })
    await flush(wrapper)

    expect(state.options?.toolbar).toContain('kege_math')
  })
})
