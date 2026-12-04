<script setup lang="ts">
/**
 * Rich-редактор текста: `UEditor` (TipTap) из Nuxt UI с закреплённой
 * панелью инструментов — по мотивам примеров из `editor.md`.
 *
 * Значение — HTML-строка: так хранится текст заданий (`TaskHtml`) и
 * подполя развёрнутого ответа Части 2. `maxLength` — лимит длины в
 * символах текста (без разметки): счётчик в панели и обрезка лишнего
 * при вводе, аналог `maxlength` у `<textarea>`.
 */
import type { EditorToolbarItem } from '@nuxt/ui'
import type { Editor } from '@tiptap/vue-3'
import type { EditorView } from '@tiptap/pm/view'
import { computed, nextTick, ref, shallowRef, watch } from 'vue'
import { Mark, Node, mergeAttributes } from '@tiptap/core'
import { TableKit } from '@tiptap/extension-table'
import katex from 'katex'

import { richTextCharCount } from '~/utils/richText'
import { mediaAbsoluteUrl, resolveMediaInElement, restoreMediaSrc } from '~/composables/useResolvedHtml'
import { restoreFormulasFromEditor, renderFormulasForEditor } from '~/utils/mathFormula'

const props = withDefaults(defineProps<{
  modelValue?: string
  placeholder?: string
  disabled?: boolean
  /** Лимит длины текста (символы без разметки): счётчик и обрезка. */
  maxLength?: number
  ariaLabel?: string
  /** Компактная панель (без заголовков, ссылок и кода) — для ответов. */
  compact?: boolean
  variantId?: number | null
}>(), {
  modelValue: '',
  placeholder: undefined,
  disabled: false,
  maxLength: undefined,
  ariaLabel: undefined,
  compact: false,
  variantId: null
})

const emit = defineEmits<{
  'update:modelValue': [value: string]
}>()

/** Полная панель — редактор условий, решений и пояснений преподавателя. */
const FULL_TOOLBAR: EditorToolbarItem[][] = [
  [
    { kind: 'undo', icon: 'i-lucide-undo', tooltip: { text: 'Отменить' } },
    { kind: 'redo', icon: 'i-lucide-redo', tooltip: { text: 'Вернуть' } }
  ],
  [
    {
      icon: 'i-lucide-heading',
      tooltip: { text: 'Заголовки' },
      content: { align: 'start' },
      items: [
        { kind: 'heading', level: 1, icon: 'i-lucide-heading-1', label: 'Заголовок 1' },
        { kind: 'heading', level: 2, icon: 'i-lucide-heading-2', label: 'Заголовок 2' },
        { kind: 'heading', level: 3, icon: 'i-lucide-heading-3', label: 'Заголовок 3' }
      ]
    },
    {
      icon: 'i-lucide-list',
      tooltip: { text: 'Списки' },
      content: { align: 'start' },
      items: [
        { kind: 'bulletList', icon: 'i-lucide-list', label: 'Маркированный список' },
        { kind: 'orderedList', icon: 'i-lucide-list-ordered', label: 'Нумерованный список' }
      ]
    },
    { kind: 'blockquote', icon: 'i-lucide-text-quote', tooltip: { text: 'Цитата' } },
    { kind: 'codeBlock', icon: 'i-lucide-square-code', tooltip: { text: 'Блок кода' } }
  ],
  [
    { kind: 'mark', mark: 'bold', icon: 'i-lucide-bold', tooltip: { text: 'Полужирный' } },
    { kind: 'mark', mark: 'italic', icon: 'i-lucide-italic', tooltip: { text: 'Курсив' } },
    { kind: 'mark', mark: 'underline', icon: 'i-lucide-underline', tooltip: { text: 'Подчёркнутый' } },
    { kind: 'mark', mark: 'strike', icon: 'i-lucide-strikethrough', tooltip: { text: 'Зачёркнутый' } },
    { kind: 'mark', mark: 'subscript', icon: 'i-lucide-subscript', tooltip: { text: 'Нижний индекс' } },
    { kind: 'mark', mark: 'superscript', icon: 'i-lucide-superscript', tooltip: { text: 'Верхний индекс' } },
    { kind: 'mark', mark: 'code', icon: 'i-lucide-code', tooltip: { text: 'Моноширинный' } }
  ],
  [
    { kind: 'link', icon: 'i-lucide-link', tooltip: { text: 'Ссылка' } },
    { kind: 'clearFormatting', icon: 'i-lucide-remove-formatting', tooltip: { text: 'Очистить форматирование' } }
  ]
]

/** Компактная панель — ответы ученика (без заголовков, ссылок и кода). */
const COMPACT_TOOLBAR: EditorToolbarItem[][] = [
  [
    { kind: 'undo', icon: 'i-lucide-undo', tooltip: { text: 'Отменить' } },
    { kind: 'redo', icon: 'i-lucide-redo', tooltip: { text: 'Вернуть' } }
  ],
  [
    { kind: 'mark', mark: 'bold', icon: 'i-lucide-bold', tooltip: { text: 'Полужирный' } },
    { kind: 'mark', mark: 'italic', icon: 'i-lucide-italic', tooltip: { text: 'Курсив' } },
    { kind: 'mark', mark: 'underline', icon: 'i-lucide-underline', tooltip: { text: 'Подчёркнутый' } },
    { kind: 'mark', mark: 'strike', icon: 'i-lucide-strikethrough', tooltip: { text: 'Зачёркнутый' } }
  ],
  [
    {
      icon: 'i-lucide-list',
      tooltip: { text: 'Списки' },
      content: { align: 'start' },
      items: [
        { kind: 'bulletList', icon: 'i-lucide-list', label: 'Маркированный список' },
        { kind: 'orderedList', icon: 'i-lucide-list-ordered', label: 'Нумерованный список' }
      ]
    },
    { kind: 'blockquote', icon: 'i-lucide-text-quote', tooltip: { text: 'Цитата' } }
  ],
  [
    { kind: 'clearFormatting', icon: 'i-lucide-remove-formatting', tooltip: { text: 'Очистить форматирование' } }
  ]
]

const toolbarItems = computed<EditorToolbarItem[][]>(() =>
  props.compact ? COMPACT_TOOLBAR : FULL_TOOLBAR
)

/** Текущая длина текста (символы без разметки) — для счётчика. */
const chars = ref(richTextCharCount(props.modelValue))

/**
 * Экземпляр `UEditor` через template ref: обработчик `@update` живёт во
 * внешней области шаблона, где нет scope слота `v-slot="{ editor }"`.
 */
const editorRef = shallowRef<{ editor?: unknown } | null>(null)
const editorRoot = ref<HTMLDivElement | null>(null)
const mathOpen = ref(false)
const mathLatex = ref('')
const mathDisplay = ref(false)
const editingFormula = ref(false)
const imageInput = ref<HTMLInputElement | null>(null)
const constructorApi = useConstructorApi()
const toast = useToast()
const editorHtml = computed(() => renderFormulasForEditor(props.modelValue))

watch(() => props.modelValue, async () => {
  await nextTick()
  if (editorRoot.value) await resolveMediaInElement(editorRoot.value)
}, { immediate: true })

const MathFormula = Node.create({
  name: 'mathFormula',
  group: 'inline',
  inline: true,
  atom: true,
  selectable: true,
  addAttributes() {
    return {
      latex: { default: '', parseHTML: (element: HTMLElement) => element.dataset.latex ?? '' },
      display: { default: false, parseHTML: (element: HTMLElement) => element.dataset.display === 'block' }
    }
  },
  parseHTML() {
    return [{ tag: 'span.math-formula[data-latex]' }]
  },
  renderHTML({ node }) {
    return ['span', {
      'class': 'math-formula',
      'data-latex': node.attrs.latex,
      'data-display': node.attrs.display ? 'block' : 'inline',
      'contenteditable': 'false'
    }, String(node.attrs.latex ?? '')]
  },
  addNodeView() {
    return ({ node }) => {
      const dom = document.createElement('span')
      dom.className = 'math-formula'
      dom.dataset.latex = node.attrs.latex
      dom.dataset.display = node.attrs.display ? 'block' : 'inline'
      dom.contentEditable = 'false'
      dom.style.display = node.attrs.display ? 'block' : 'inline-block'
      dom.innerHTML = katex.renderToString(String(node.attrs.latex ?? ''), {
        displayMode: Boolean(node.attrs.display), throwOnError: false, strict: 'ignore', output: 'html'
      })
      return { dom }
    }
  }
})

// Нижний/верхний индекс: важно для задач ЕГЭ (основания систем счисления, степени).
// Без этих расширений TipTap отбрасывает <sub>/<sup> при парсинге HTML (например, при импорте).
const SubscriptMark = Mark.create({
  name: 'subscript',
  excludes: 'superscript',
  parseHTML() {
    return [{ tag: 'sub' }]
  },
  renderHTML({ HTMLAttributes }) {
    return ['sub', mergeAttributes(HTMLAttributes), 0]
  }
})

const SuperscriptMark = Mark.create({
  name: 'superscript',
  excludes: 'subscript',
  parseHTML() {
    return [{ tag: 'sup' }]
  },
  renderHTML({ HTMLAttributes }) {
    return ['sup', mergeAttributes(HTMLAttributes), 0]
  }
})

const editorExtensions = [
  MathFormula,
  SubscriptMark,
  SuperscriptMark,
  TableKit.configure({ table: { resizable: true } })
]

function editorInstance(): Editor | undefined {
  return editorRef.value?.editor as Editor | undefined
}

function openFormulaDialog(): void {
  const editor = editorInstance()
  editingFormula.value = editor?.isActive('mathFormula') ?? false
  const attrs = editingFormula.value ? editor?.getAttributes('mathFormula') : undefined
  mathLatex.value = String(attrs?.latex ?? '')
  mathDisplay.value = Boolean(attrs?.display)
  mathOpen.value = true
}

function saveFormula(value: { latex: string, display: boolean }): void {
  const editor = editorInstance()
  if (!editor) return
  if (editingFormula.value && editor.isActive('mathFormula')) {
    editor.chain().focus().deleteSelection().insertContent({ type: 'mathFormula', attrs: value }).run()
  } else {
    editor.chain().focus().insertContent({ type: 'mathFormula', attrs: value }).run()
  }
  mathOpen.value = false
}

async function uploadImage(file: File): Promise<void> {
  if (!file.type.startsWith('image/')) return
  try {
    const asset = await constructorApi.uploadMedia(file, props.variantId ?? undefined)
    editorInstance()?.chain().focus().setImage({ src: mediaAbsoluteUrl(asset.id), alt: asset.filename }).run()
  } catch (error) {
    toast.add({ title: 'Не удалось вставить изображение', description: error instanceof Error ? error.message : undefined, color: 'error' })
  }
}

function handlePaste(_view: EditorView, event: ClipboardEvent): boolean {
  const images = Array.from(event.clipboardData?.items ?? [])
    .filter(item => item.type.startsWith('image/'))
    .map(item => item.getAsFile())
    .filter((file): file is File => file !== null)
  if (!images.length) return false
  event.preventDefault()
  void images.reduce((pending, file) => pending.then(() => uploadImage(file)), Promise.resolve())
  return true
}

function onImagePicked(event: Event): void {
  const input = event.target as HTMLInputElement
  const files = Array.from(input.files ?? [])
  input.value = ''
  void files.reduce((pending, file) => pending.then(() => uploadImage(file)), Promise.resolve())
}

function removeFormula(): void {
  editorInstance()?.chain().focus().deleteSelection().run()
  mathOpen.value = false
}

/**
 * Длина текста документа: текстовые символы и переносы строк (`hardBreak`).
 * Границы абзацев не считаются — как и в `richTextCharCount`.
 */
function docCharCount(editor: Editor): number {
  let count = 0
  editor.state.doc.descendants((node) => {
    if (node.isText) {
      count += node.text?.length ?? 0
    } else if (node.isLeaf && node.type.name === 'hardBreak') {
      count += 1
    }
  })
  return count
}

/** Обрезает документ до первых `max` символов текста (как `maxlength` у textarea). */
function clampTo(editor: Editor, max: number): void {
  let count = 0
  let from = -1
  editor.state.doc.descendants((node, pos) => {
    if (from !== -1) return false
    if (node.isText && node.text) {
      const next = count + node.text.length
      if (next > max) {
        from = pos + (max - count)
        return false
      }
      count = next
    } else if (node.isLeaf && node.type.name === 'hardBreak') {
      count += 1
      if (count > max) {
        from = pos
        return false
      }
    }
    return true
  })
  if (from !== -1) {
    editor.chain().deleteRange({ from, to: editor.state.doc.content.size }).run()
  }
}

function onInput(value: string): void {
  if (props.maxLength !== undefined) {
    const editor = editorRef.value?.editor as Editor | undefined
    const count = editor ? docCharCount(editor) : richTextCharCount(value)
    chars.value = count
    if (editor && count > props.maxLength) {
      // Обрезка вызовет ещё одно обновление — его уже отправляем родителю.
      clampTo(editor, props.maxLength)
      return
    }
  }
  emit('update:modelValue', restoreMediaSrc(restoreFormulasFromEditor(value)))
}
</script>

<template>
  <div
    ref="editorRoot"
    class="w-full overflow-hidden rounded-md border border-default"
    :aria-label="ariaLabel"
  >
    <UEditor
      ref="editorRef"
      v-slot="{ editor }"
      :model-value="editorHtml"
      content-type="html"
      :placeholder="placeholder"
      :editable="!disabled"
      :extensions="editorExtensions"
      :editor-props="{ handlePaste }"
      :ui="{ content: 'min-h-24' }"
      class="w-full"
      @update:model-value="onInput($event)"
    >
      <div class="flex items-center gap-2 border-b border-muted px-2 py-1">
        <UEditorToolbar
          :editor="editor"
          :items="toolbarItems"
          class="min-w-0 flex-1 overflow-x-auto"
        />
        <UButton
          icon="i-lucide-square-function"
          color="neutral"
          variant="ghost"
          size="xs"
          aria-label="Вставить формулу"
          @click="openFormulaDialog"
        />
        <UButton
          icon="i-lucide-subscript"
          color="neutral"
          :variant="editor.isActive('subscript') ? 'soft' : 'ghost'"
          size="xs"
          aria-label="Нижний индекс"
          @click="editor.chain().focus().toggleMark('subscript').run()"
        />
        <UButton
          icon="i-lucide-superscript"
          color="neutral"
          :variant="editor.isActive('superscript') ? 'soft' : 'ghost'"
          size="xs"
          aria-label="Верхний индекс"
          @click="editor.chain().focus().toggleMark('superscript').run()"
        />
        <UButton
          icon="i-lucide-table"
          color="neutral"
          variant="ghost"
          size="xs"
          aria-label="Вставить таблицу"
          @click="editor.chain().focus().insertTable({ rows: 3, cols: 3, withHeaderRow: true }).run()"
        />
        <UButton
          icon="i-lucide-image"
          color="neutral"
          variant="ghost"
          size="xs"
          aria-label="Вставить изображение"
          @click="imageInput?.click()"
        />
        <template v-if="editor.isActive('table')">
          <UButton
            icon="i-lucide-plus"
            color="neutral"
            variant="ghost"
            size="xs"
            aria-label="Добавить строку"
            @click="editor.chain().focus().addRowAfter().run()"
          />
          <UButton
            icon="i-lucide-plus"
            color="neutral"
            variant="ghost"
            size="xs"
            aria-label="Добавить столбец"
            @click="editor.chain().focus().addColumnAfter().run()"
          />
          <UButton
            icon="i-lucide-trash"
            color="error"
            variant="ghost"
            size="xs"
            aria-label="Удалить таблицу"
            @click="editor.chain().focus().deleteTable().run()"
          />
        </template>
        <span
          v-if="maxLength"
          class="shrink-0 font-mono text-xs tabular-nums"
          :class="chars > maxLength ? 'text-error' : 'text-muted'"
        >{{ chars }}/{{ maxLength }}</span>
      </div>
    </UEditor>
    <input
      ref="imageInput"
      class="hidden"
      type="file"
      accept="image/*"
      multiple
      @change="onImagePicked"
    >
    <LazyMathFormulaDialog
      v-if="mathOpen"
      :latex="mathLatex"
      :display="mathDisplay"
      :editing="editingFormula"
      @submit="saveFormula"
      @remove="removeFormula"
      @cancel="mathOpen = false"
    />
  </div>
</template>

<style scoped>
:deep([contenteditable='true'] table) {
  width: 100%;
  border-collapse: collapse;
  table-layout: fixed;
}

:deep([contenteditable='true'] th),
:deep([contenteditable='true'] td) {
  min-width: 3rem;
  border: 1px solid var(--ui-border);
  padding: 0.375rem 0.5rem;
  vertical-align: top;
}

:deep([contenteditable='true'] th) {
  background: var(--ui-bg-elevated);
  font-weight: 600;
}

:deep(.math-formula) {
  cursor: pointer;
}
</style>
