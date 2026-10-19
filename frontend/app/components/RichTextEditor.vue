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
import { computed, ref, shallowRef } from 'vue'

import { richTextCharCount } from '~/utils/richText'

const props = withDefaults(defineProps<{
  modelValue?: string
  placeholder?: string
  disabled?: boolean
  /** Лимит длины текста (символы без разметки): счётчик и обрезка. */
  maxLength?: number
  ariaLabel?: string
  /** Компактная панель (без заголовков, ссылок и кода) — для ответов. */
  compact?: boolean
}>(), {
  modelValue: '',
  placeholder: undefined,
  disabled: false,
  maxLength: undefined,
  ariaLabel: undefined,
  compact: false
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
  emit('update:modelValue', value)
}
</script>

<template>
  <div
    class="w-full overflow-hidden rounded-md border border-default"
    :aria-label="ariaLabel"
  >
    <UEditor
      ref="editorRef"
      v-slot="{ editor }"
      :model-value="modelValue"
      content-type="html"
      :placeholder="placeholder"
      :editable="!disabled"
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
        <span
          v-if="maxLength"
          class="shrink-0 font-mono text-xs tabular-nums"
          :class="chars > maxLength ? 'text-error' : 'text-muted'"
        >{{ chars }}/{{ maxLength }}</span>
      </div>
    </UEditor>
  </div>
</template>
