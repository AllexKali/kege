<script setup lang="ts">
/**
 * Диалог ввода/правки формулы: MathLive (`<math-field>`) + текстовое поле LaTeX.
 *
 * MathLive даёт WYSIWYG-ввод с виртуальной клавиатурой и подсветкой ошибок,
 * текстовое поле — быстрый способ вставить/поправить LaTeX вручную.
 * В текст задания формула попадает как `\( … \)` / `\[ … \]` — см.
 * `utils/mathFormula.ts`.
 *
 * Компонент грузится лениво (`LazyMathFormulaDialog` в `TinyRichEditor`),
 * поэтому ~800 КБ MathLive не попадают в основной бандл.
 */
import 'mathlive/static.css'
// Регистрирует кастомный элемент `<math-field>` (JS-часть MathLive).
import 'mathlive'

const props = withDefaults(defineProps<{
  latex?: string
  display?: boolean
  /** Правка существующей формулы: показывает «Удалить» и «Сохранить». */
  editing?: boolean
}>(), {
  latex: '',
  display: false,
  editing: false
})

const emit = defineEmits<{
  submit: [value: { latex: string, display: boolean }]
  remove: []
  cancel: []
}>()

/** Минимум возможностей MathLive, которые использует диалог. */
interface MathfieldLike extends HTMLElement {
  value: string
  focus: () => void
  executeCommand: (command: string) => void
  mathVirtualKeyboardPolicy: 'auto' | 'manual' | 'sandboxed'
}

/**
 * Виртуальная клавиатура MathLive живёт в `document.body`, а не внутри
 * модалки, поэтому состоянием её видимости управляем вручную.
 */
interface VirtualKeyboardLike extends EventTarget {
  visible: boolean
  show: (options?: { animate?: boolean }) => void
  hide: (options?: { animate?: boolean }) => void
}

const field = ref<HTMLElement | null>(null)
const latexText = ref(props.latex)
const display = ref(props.display)
const error = ref('')
const keyboardVisible = ref(false)

const fieldElement = (): MathfieldLike | null => field.value as MathfieldLike | null

function virtualKeyboard(): VirtualKeyboardLike | null {
  const kbd = (window as unknown as { mathVirtualKeyboard?: VirtualKeyboardLike }).mathVirtualKeyboard
  return kbd ?? null
}

function onKeyboardToggle(): void {
  keyboardVisible.value = Boolean(virtualKeyboard()?.visible)
}

/**
 * Клик по виртуальной клавиатуре не должен закрывать модалку: клавиатура
 * MathLive живёт в `document.body`, а Nuxt UI закрывает окно по `pointerdown`
 * (и по `click` на сенсорных экранах) вне содержимого окна. Останавливаем
 * всплытие события — до `document` оно не дойдёт.
 */
function stopKeyboardEvent(event: Event): void {
  const target = event.target as Element | null
  if (target?.closest?.('.ML__keyboard')) {
    event.stopPropagation()
  }
}

onMounted(async () => {
  await nextTick()
  const mathfield = fieldElement()
  if (!mathfield) {
    return
  }
  // Политика 'manual' — иначе MathLive прячет клавиатуру, как только фокус
  // уходит из поля (например, на кнопку «Клавиатура» или на поле LaTeX).
  mathfield.mathVirtualKeyboardPolicy = 'manual'
  mathfield.value = props.latex
  mathfield.focus()
  const kbd = virtualKeyboard()
  kbd?.addEventListener('virtual-keyboard-toggle', onKeyboardToggle)
  document.body.addEventListener('pointerdown', stopKeyboardEvent)
  document.body.addEventListener('click', stopKeyboardEvent)
  keyboardVisible.value = Boolean(kbd?.visible)
  // На сенсорных устройствах клавиатура раньше появлялась сама (политика
  // 'auto') — показываем её при открытии диалога.
  if (window.matchMedia?.('(pointer: coarse)').matches) {
    showKeyboard()
  }
})

onBeforeUnmount(() => {
  const kbd = virtualKeyboard()
  kbd?.removeEventListener('virtual-keyboard-toggle', onKeyboardToggle)
  document.body.removeEventListener('pointerdown', stopKeyboardEvent)
  document.body.removeEventListener('click', stopKeyboardEvent)
  // Клавиатура остаётся в DOM после закрытия модалки — гасим её.
  kbd?.hide()
})

/** Ввод в MathLive обновляет текстовое поле LaTeX (обратной петли нет). */
function onFieldInput(): void {
  const mathfield = fieldElement()
  if (mathfield) {
    latexText.value = mathfield.value
  }
  error.value = ''
}

/** Ручная правка LaTeX сразу перерисовывает формулу в MathLive. */
function onLatexChange(value: string): void {
  const mathfield = fieldElement()
  if (mathfield) {
    mathfield.value = value
  }
  error.value = ''
}

function showKeyboard(): void {
  fieldElement()?.executeCommand('showVirtualKeyboard')
}

function toggleKeyboard(): void {
  const mathfield = fieldElement()
  if (!mathfield) {
    return
  }
  if (virtualKeyboard()?.visible) {
    virtualKeyboard()?.hide({ animate: true })
    keyboardVisible.value = false
  } else {
    showKeyboard()
  }
  // Фокус должен остаться в поле: MathLive отправляет нажатия виртуальных
  // клавиш в сфокусированное поле.
  mathfield.focus()
}

function toggleDisplay(): void {
  display.value = !display.value
}

function submit(): void {
  const mathfield = fieldElement()
  // Пустое поле MathLive может вернуть как `\placeholder{…}` — это не формула.
  const raw = (mathfield?.value ?? '').replace(/\\placeholder\{[^}]*\}/g, '').trim()
  const latex = raw || latexText.value.trim()
  if (!latex) {
    error.value = 'Введите формулу — например, x^2 или \\frac{1}{2}'
    return
  }
  emit('submit', { latex, display: display.value })
}

/** Закрытие кликом по подложке/крестику = отмена. */
function onOpenChange(open: boolean): void {
  if (!open) {
    emit('cancel')
  }
}
</script>

<template>
  <UModal
    :open="true"
    title="Формула"
    description="Наберите формулу или вставьте LaTeX — на странице задания она отрендерится через KaTeX."
    :ui="{ content: 'max-w-2xl' }"
    @update:open="onOpenChange"
  >
    <template #body>
      <div class="space-y-3">
        <math-field
          ref="field"
          class="math-field w-full rounded-md border border-default px-2 py-1"
          math-virtual-keyboard-policy="manual"
          @input="onFieldInput"
        />

        <div class="flex flex-wrap items-center gap-2">
          <UButton
            size="xs"
            color="neutral"
            :variant="display ? 'solid' : 'outline'"
            icon="i-lucide-align-center"
            :label="display ? 'Блочная формула' : 'Строчная формула'"
            @click="toggleDisplay"
          />
          <UButton
            size="xs"
            color="neutral"
            :variant="keyboardVisible ? 'solid' : 'outline'"
            icon="i-lucide-keyboard"
            :label="keyboardVisible ? 'Скрыть клавиатуру' : 'Клавиатура'"
            :aria-pressed="keyboardVisible"
            @click="toggleKeyboard"
          />
          <span class="text-xs text-muted">
            {{ display ? 'По центру, отдельной строкой (\\[ … \\])' : 'Внутри строки (\\( … \\))' }}
          </span>
        </div>

        <div>
          <label class="mb-1 block text-xs text-muted">LaTeX</label>
          <UTextarea
            v-model="latexText"
            :rows="2"
            class="w-full"
            placeholder="\frac{1}{2} или \sqrt{x^2 + y^2}"
            @update:model-value="onLatexChange"
          />
        </div>

        <p
          v-if="error"
          class="text-sm text-error"
        >
          {{ error }}
        </p>
      </div>
    </template>

    <template #footer>
      <div class="flex w-full items-center gap-2">
        <UButton
          v-if="editing"
          color="error"
          variant="ghost"
          icon="i-lucide-trash-2"
          label="Удалить"
          @click="emit('remove')"
        />
        <div class="ml-auto flex items-center gap-2">
          <UButton
            color="neutral"
            variant="ghost"
            label="Отмена"
            @click="emit('cancel')"
          />
          <UButton
            icon="i-lucide-check"
            :label="editing ? 'Сохранить' : 'Вставить'"
            @click="submit"
          />
        </div>
      </div>
    </template>
  </UModal>
</template>

<style scoped>
.math-field {
  /* MathLive по умолчанию рисует поле высотой в строку — для редактора мало. */
  min-height: 3.5rem;
  font-size: 1.15rem;
}
</style>
