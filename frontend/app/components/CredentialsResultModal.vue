<script setup lang="ts">
/** Показывает выданные логины и пароли, чтобы учитель передал их ученикам. */
const open = defineModel<boolean>('open', { default: false })

const props = withDefaults(defineProps<{
  title?: string
  description?: string
  items?: { username: string, password: string | null }[]
}>(), {
  title: 'Учётные данные',
  description: 'Сохраните и передайте их ученикам. Изначальный пароль перестанет отображаться, как только ученик сменит его сам.',
  items: () => []
})

const { copy } = useCopyToClipboard()

const plainText = computed(() =>
  props.items.map(item => `${item.username}\t${item.password ?? ''}`).join('\n')
)

function copyAll() {
  copy(plainText.value, 'Все данные скопированы')
}

function copyOne(item: { username: string, password: string | null }) {
  copy(`${item.username}\t${item.password ?? ''}`, 'Логин и пароль скопированы')
}

/**
 * Экранирует поле для CSV (RFC 4180): оборачивает в кавычки и удваивает
 * внутренние кавычки. Значения, начинающиеся с =,+,-,@, нейтрализуем, чтобы
 * таблицы не восприняли их как формулу (CSV-инъекция).
 */
function csvField(value: string): string {
  const safe = /^[=+\-@\t\r]/.test(value) ? `'${value}` : value
  return `"${safe.replace(/"/g, '""')}"`
}

function downloadCsv() {
  const rows = [
    ['login', 'password'].map(csvField).join(','),
    ...props.items.map(item => [item.username, item.password ?? ''].map(csvField).join(','))
  ]
  const blob = new Blob(['\uFEFF' + rows.join('\r\n')], { type: 'text/csv;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = 'kege-credentials.csv'
  link.click()
  URL.revokeObjectURL(url)
}
</script>

<template>
  <UModal
    v-model:open="open"
    :title="title"
    :description="description"
    :ui="{ content: 'sm:max-w-lg' }"
  >
    <template #body>
      <ul class="divide-y divide-default rounded-lg border border-default max-h-80 overflow-y-auto">
        <li
          v-for="item in items"
          :key="item.username"
          class="flex items-center justify-between gap-3 px-3 py-2"
        >
          <div class="min-w-0">
            <p class="font-medium text-highlighted truncate">
              {{ item.username }}
            </p>
            <p class="font-mono text-sm text-muted truncate">
              {{ item.password || '—' }}
            </p>
          </div>
          <UButton
            icon="i-lucide-copy"
            color="neutral"
            variant="ghost"
            size="xs"
            aria-label="Скопировать"
            @click="copyOne(item)"
          />
        </li>
      </ul>
    </template>

    <template #footer>
      <div class="flex items-center justify-between gap-2 w-full">
        <UButton
          label="Скачать CSV"
          icon="i-lucide-download"
          color="neutral"
          variant="subtle"
          @click="downloadCsv"
        />
        <div class="flex items-center gap-2">
          <UButton
            label="Копировать всё"
            icon="i-lucide-clipboard-list"
            color="neutral"
            variant="subtle"
            :disabled="!items.length"
            @click="copyAll"
          />
          <UButton
            label="Готово"
            color="primary"
            @click="open = false"
          />
        </div>
      </div>
    </template>
  </UModal>
</template>
