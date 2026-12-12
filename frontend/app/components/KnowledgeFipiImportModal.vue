<script setup lang="ts">
import type { FipiImportResponse, FipiOptionsResponse } from '~/types/api'

/**
 * Импорт подборки заданий напрямую из открытого банка ФИПИ в базу знаний.
 * Сервер сам скачивает страницы ege.fipi.ru по предмету/теме/типу задания,
 * вариант не создаётся — учитель сам собирает его из импортированных заданий.
 */
const open = defineModel<boolean>('open', { default: false })
const props = withDefaults(defineProps<{ defaultSubject?: string }>(), { defaultSubject: '' })

const emit = defineEmits<{ imported: [FipiImportResponse] }>()

const api = useKnowledgeApi()
const toast = useToast()

const options = ref<FipiOptionsResponse | null>(null)
const loadingOptions = ref(false)
const submitting = ref(false)
const errorMessage = ref('')

const subject = ref('')
const theme = ref('')
const qkind = ref('')
const qid = ref('')
const limit = ref(20)

const subjectItems = computed(() =>
  (options.value?.subjects ?? []).map(item => ({ label: item.label, value: item.subject }))
)
const qkindItems = computed(() => [
  { label: 'Все типы заданий', value: '' },
  ...(options.value?.qkinds ?? []).map(item => ({ label: item.label, value: item.value }))
])
const limitItems = [10, 20, 50, 100, 200].map(value => ({ label: String(value), value }))

const subjectLabel = computed(
  () => options.value?.subjects.find(item => item.subject === subject.value)?.label ?? subject.value
)

async function loadOptions() {
  loadingOptions.value = true
  errorMessage.value = ''
  try {
    options.value = await api.fipiOptions()
    const available = options.value.subjects
    // Со страницы базы знаний передаётся текущий предмет — выбираем его, если он поддерживается.
    const preferred = props.defaultSubject && available.some(item => item.subject === props.defaultSubject)
      ? props.defaultSubject
      : available[0]?.subject ?? ''
    if (!subject.value || !available.some(item => item.subject === subject.value)) {
      subject.value = preferred
    }
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось загрузить список предметов ФИПИ')
  } finally {
    loadingOptions.value = false
  }
}

watch(open, (value) => {
  if (!value) {
    return
  }
  errorMessage.value = ''
  theme.value = ''
  qkind.value = ''
  qid.value = ''
  limit.value = 20
  loadOptions()
})

async function submit() {
  errorMessage.value = ''
  if (!subject.value) {
    errorMessage.value = 'Выберите предмет'
    return
  }
  submitting.value = true
  try {
    const res = await api.importFipi({
      subject: subject.value,
      theme: qid.value.trim() ? '' : theme.value.trim(),
      qkind: qid.value.trim() ? '' : qkind.value,
      qid: qid.value.trim(),
      limit: Number(limit.value)
    })
    const total = res.total_in_bank ? ` из ${res.total_in_bank}` : ''
    toast.add({
      title: 'Задания ФИПИ добавлены в базу знаний',
      description: `«${subjectLabel.value}» — скачано ${res.fetched}${total}, новых: ${res.imported}, уже было: ${res.reused}. Черновиков: ${res.drafts}. Заполните ответы и добавьте задания в вариант.`,
      color: 'success'
    })
    emit('imported', res)
    open.value = false
  } catch (err) {
    errorMessage.value = apiErrorMessage(
      err,
      'Не удалось скачать задания с ege.fipi.ru. Проверьте соединение и повторите попытку.'
    )
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <UModal
    v-model:open="open"
    title="Импорт из банка ФИПИ"
    description="Сервер скачает задания с ege.fipi.ru по выбранному предмету, теме, типу или номеру задания и добавит их в базу знаний. Вариант не создаётся — его вы соберёте сами."
    :close="!submitting"
    :dismissible="!submitting"
  >
    <template #body>
      <form
        class="space-y-4"
        @submit.prevent="submit"
      >
        <UAlert
          color="info"
          variant="subtle"
          icon="i-lucide-info"
          title="Банк ФИПИ не публикует ответы"
          description="Задания с автопроверкой импортируются как черновики. Заполните ключи в базе знаний, а затем добавьте задания в вариант. Номер задания КИМ берётся из подсказки ФИПИ, если он там есть."
        />

        <UAlert
          v-if="errorMessage"
          color="error"
          variant="subtle"
          icon="i-lucide-triangle-alert"
          :description="errorMessage"
        />

        <UAlert
          v-if="!loadingOptions && options && !options.subjects.length"
          color="warning"
          variant="subtle"
          icon="i-lucide-lock"
          title="Нет доступных предметов"
          description="ФИПИ-импорт поддерживается только для обществознания, истории и информатики, и предмет должен быть назначен учителю."
        />

        <UFormField
          label="Предмет"
          name="subject"
          required
        >
          <USelect
            v-model="subject"
            :items="subjectItems"
            :loading="loadingOptions"
            :disabled="submitting || loadingOptions || !subjectItems.length"
            placeholder="Выберите предмет"
            class="w-full"
          />
        </UFormField>

        <UFormField
          label="Номер задания в банке"
          name="qid"
          hint="Необязательно"
          description="ID задания со страницы банка ФИПИ, например 4F4A4E. Если он указан, тема и тип задания не используются."
        >
          <UInput
            v-model="qid"
            type="text"
            maxlength="64"
            placeholder="Например, 4F4A4E"
            :disabled="submitting"
            class="w-full"
          />
        </UFormField>

        <UFormField
          label="Тема (КЭС)"
          name="theme"
          hint="Необязательно"
          description="Коды через запятую, например 3.8 или 1.1,1.2. Пусто — все темы."
        >
          <UInput
            v-model="theme"
            type="text"
            maxlength="255"
            placeholder="Например, 3.8"
            :disabled="submitting || Boolean(qid.trim())"
            class="w-full"
          />
        </UFormField>

        <UFormField
          label="Тип задания"
          name="qkind"
          hint="Необязательно"
        >
          <USelect
            v-model="qkind"
            :items="qkindItems"
            :disabled="submitting || loadingOptions || Boolean(qid.trim())"
            class="w-full"
          />
        </UFormField>

        <UFormField
          label="Сколько заданий скачать"
          name="limit"
          description="Первые N заданий по выбранному фильтру. Больше 100 — это несколько страниц банка."
        >
          <USelect
            v-model="limit"
            :items="limitItems"
            :disabled="submitting"
            class="w-full"
          />
        </UFormField>

        <p
          v-if="submitting"
          class="flex items-center gap-2 text-sm text-muted"
        >
          <UIcon
            name="i-lucide-loader-circle"
            class="size-4 animate-spin"
          />
          Скачиваем задания с ege.fipi.ru — это может занять несколько секунд…
        </p>
      </form>
    </template>

    <template #footer>
      <div class="flex items-center justify-end gap-2 w-full">
        <UButton
          label="Отмена"
          color="neutral"
          variant="ghost"
          :disabled="submitting"
          @click="open = false"
        />
        <UButton
          label="Скачать и добавить в базу"
          icon="i-lucide-download"
          color="primary"
          :loading="submitting"
          :disabled="loadingOptions || !subjectItems.length"
          @click="submit"
        />
      </div>
    </template>
  </UModal>
</template>
