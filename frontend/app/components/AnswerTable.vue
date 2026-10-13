<script setup lang="ts">
/**
 * Табличное поле ответа для заданий 25, 26 и 27.
 *
 * Задание 25 — таблица 10×2, задания 26 и 27 — 1×2. Все ячейки вводятся в
 * одну строку ответа: ячейки соединяются пробелом, строки — переводом строки
 * (пустые строки отбрасываются). При вставке текста «123 345» в любую ячейку
 * значения раскладываются по ячейкам начиная с неё (умная вставка).
 */
const props = withDefaults(defineProps<{
  modelValue: string
  rows: number
  cols: number
  disabled?: boolean
  /** Только для показа (например, ключ ответа в просмотре варианта учителем). */
  readonly?: boolean
}>(), {
  disabled: false,
  readonly: false
})

const emit = defineEmits<{
  'update:modelValue': [value: string]
}>()

const root = ref<HTMLElement | null>(null)

/** Разбирает строку ответа в сетку, раскладывая значения построчно. */
function parseValue(value: string): string[][] {
  const tokens = String(value ?? '')
    .replace(/\\[nrt]/g, ' ')
    .split(/\s+/)
    .filter(Boolean)
  const grid: string[][] = []
  let index = 0
  for (let row = 0; row < props.rows; row += 1) {
    const line: string[] = []
    for (let col = 0; col < props.cols; col += 1) {
      line.push(tokens[index] ?? '')
      index += 1
    }
    grid.push(line)
  }
  return grid
}

/** Собирает сетку в строку: строки через перевод строки, ячейки через пробел. */
function serializeGrid(grid: string[][]): string {
  return grid
    .map(row => row.map(cell => cell.trim()).filter(Boolean).join(' '))
    .filter(row => row.length > 0)
    .join('\n')
}

const cells = ref<string[][]>(parseValue(props.modelValue))

watch(() => props.modelValue, (value) => {
  if (value === serializeGrid(cells.value)) {
    return
  }
  cells.value = parseValue(value)
})

function commit(): void {
  emit('update:modelValue', serializeGrid(cells.value))
}

function cellAt(row: number, col: number): string {
  return cells.value[row]?.[col] ?? ''
}

function focusCell(row: number, col: number): void {
  if (row < 0 || col < 0 || row >= props.rows || col >= props.cols) {
    return
  }
  const el = root.value?.querySelector<HTMLInputElement>(`[data-cell="${row}-${col}"]`)
  el?.focus()
}

function onCellInput(row: number, col: number, event: Event): void {
  if (props.readonly) {
    return
  }
  const input = event.target as HTMLInputElement
  const line = cells.value[row]
  if (!line) {
    return
  }
  line[col] = input.value.replace(/\s+/g, ' ').trim()
  commit()
}

function onCellPaste(row: number, col: number, event: ClipboardEvent): void {
  if (props.readonly) {
    return
  }
  const text = event.clipboardData?.getData('text') ?? ''
  const tokens = text
    .replace(/\\[nrt]/g, ' ')
    .split(/\s+/)
    .filter(Boolean)
  if (tokens.length === 0) {
    return
  }
  event.preventDefault()

  const grid = cells.value.map(line => [...line])
  let currentRow = row
  let currentCol = col
  for (const token of tokens) {
    const line = grid[currentRow]
    if (!line) {
      break
    }
    line[currentCol] = token
    currentCol += 1
    if (currentCol >= props.cols) {
      currentCol = 0
      currentRow += 1
    }
  }
  cells.value = grid
  commit()
  nextTick(() => focusCell(currentRow, currentCol))
}

function onEnter(row: number, col: number): void {
  focusCell(row + 1, col)
}

function onBackspaceEmpty(row: number, col: number, event: KeyboardEvent): void {
  if (col > 0) {
    focusCell(row, col - 1)
  } else if (row > 0) {
    focusCell(row - 1, props.cols - 1)
  }
  void event
}
</script>

<template>
  <div
    ref="root"
    class="inline-block overflow-hidden rounded-lg border border-default"
  >
    <table class="border-collapse text-sm">
      <thead>
        <tr>
          <th class="w-8 border border-default bg-elevated px-2 py-1 text-xs font-medium text-muted" />
          <th
            v-for="col in cols"
            :key="`head-${col}`"
            class="min-w-24 border border-default bg-elevated px-2 py-1 text-xs font-medium text-muted"
          >
            {{ col }}
          </th>
        </tr>
      </thead>
      <tbody>
        <tr
          v-for="row in rows"
          :key="`row-${row}`"
        >
          <td class="border border-default bg-elevated px-2 py-1 text-center text-xs text-muted">
            {{ row }}
          </td>
          <td
            v-for="col in cols"
            :key="`cell-${row}-${col}`"
            class="border border-default p-0"
          >
            <input
              :data-cell="`${row - 1}-${col - 1}`"
              :value="cellAt(row - 1, col - 1)"
              type="text"
              inputmode="numeric"
              autocomplete="off"
              :disabled="disabled"
              :readonly="readonly"
              :tabindex="readonly ? -1 : undefined"
              :aria-label="`Строка ${row}, столбец ${col}`"
              class="w-full min-w-24 bg-transparent px-2 py-1 font-mono text-sm text-highlighted outline-none focus:bg-elevated disabled:opacity-60 readonly:focus:bg-transparent"
              :class="readonly ? 'cursor-default' : ''"
              @input="onCellInput(row - 1, col - 1, $event)"
              @paste="onCellPaste(row - 1, col - 1, $event)"
              @keydown.enter.prevent="onEnter(row - 1, col - 1)"
              @keydown.backspace="($event) => { if (!($event.target as HTMLInputElement).value) onBackspaceEmpty(row - 1, col - 1, $event) }"
            >
          </td>
        </tr>
      </tbody>
    </table>
  </div>
</template>
