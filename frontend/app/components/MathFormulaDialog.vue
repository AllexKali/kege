<script setup lang="ts">
/**
 * Диалог ввода/правки формулы: MathLive (`<math-field>`) + текстовое поле LaTeX.
 *
 * MathLive даёт WYSIWYG-ввод с виртуальной клавиатурой и подсветкой ошибок,
 * текстовое поле — быстрый способ вставить/поправить LaTeX вручную.
 * В текст задания формула попадает как `\( … \)` / `\[ … \]` — см.
 * `utils/mathFormula.ts`.
 *
 * Компонент грузится лениво (`LazyMathFormulaDialog` в `RichTextEditor`),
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
}

/** Статическая часть MathLive: настройки, общие для всех полей. */
interface MathfieldElementStatic {
  soundsDirectory: string | null
}

/** Глобальная виртуальная клавиатура MathLive (рендерится в `document.body`). */
interface VirtualKeyboardLike {
  visible: boolean
  addEventListener: (type: string, callback: () => void) => void
  removeEventListener: (type: string, callback: () => void) => void
}

const field = ref<HTMLElement | null>(null)
const latexText = ref(props.latex)
const display = ref(props.display)
const error = ref('')
/** Клавиатура открыта: клик по ней не должен считаться кликом «мимо окна». */
const keyboardVisible = ref(false)

const fieldElement = (): MathfieldLike | null => field.value as MathfieldLike | null
const virtualKeyboard = (): VirtualKeyboardLike | null =>
  (window as unknown as { mathVirtualKeyboard?: VirtualKeyboardLike }).mathVirtualKeyboard ?? null

function onKeyboardToggle(): void {
  keyboardVisible.value = Boolean(virtualKeyboard()?.visible)
}

onMounted(async () => {
  // MathLive по умолчанию ищет звуки рядом с JS-бандлом (/_nuxt/sounds/),
  // но мы их не поставляем. Без этого каждый plonk даёт 404 в консоли.
  const mathfieldClass = (globalThis as unknown as {
    MathfieldElement?: MathfieldElementStatic
  }).MathfieldElement
  if (mathfieldClass) {
    mathfieldClass.soundsDirectory = null
  }

  const keyboard = virtualKeyboard()
  if (keyboard) {
    keyboard.addEventListener('virtual-keyboard-toggle', onKeyboardToggle)
    keyboardVisible.value = keyboard.visible
  }

  await nextTick()
  const mathfield = fieldElement()
  if (!mathfield) {
    return
  }
  mathfield.value = props.latex
  mathfield.focus()
})

onBeforeUnmount(() => {
  virtualKeyboard()?.removeEventListener('virtual-keyboard-toggle', onKeyboardToggle)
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

function toggleKeyboard(): void {
  const mathfield = fieldElement()
  if (!mathfield) {
    return
  }
  // Кнопка забирает фокус у поля, и MathLive прячет клавиатуру через 300 мс.
  // Возвращаем фокус до переключения, а `pointerdown.prevent` ниже не даёт
  // кнопке забрать его повторно.
  mathfield.focus()
  mathfield.executeCommand('toggleVirtualKeyboard')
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
    :dismissible="!keyboardVisible"
    :ui="{ content: 'max-w-2xl' }"
    @update:open="onOpenChange"
  >
    <template #body>
      <div class="space-y-3">
        <math-field
          ref="field"
          class="math-field w-full rounded-md border border-default px-2 py-1"
          @input="onFieldInput"
        />

        <div class="flex flex-wrap items-center gap-2">
          <UButton
            size="xs"
            color="neutral"
            :variant="display ? 'solid' : 'outline'"
            icon="i-lucide-align-center"
            :label="display ? 'Блочная формула' : 'Строчная формула'"
            @pointerdown.prevent
            @click="toggleDisplay"
          />
          <UButton
            size="xs"
            color="neutral"
            variant="outline"
            icon="i-lucide-keyboard"
            label="Клавиатура"
            @pointerdown.prevent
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
