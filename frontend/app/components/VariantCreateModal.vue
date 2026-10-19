<script setup lang="ts">
import type { Subject } from '~/types/api'

/**
 * Создание пустого варианта вручную (Этап 2, ТЗ раздел 8).
 *
 * Предмет выбирается из доступных пользователю; после создания переходим на
 * страницу варианта, где задания добавляются конструктором.
 */
const open = defineModel<boolean>('open', { default: false })

const emit = defineEmits<{ created: [variantId: number] }>()

const api = useConstructorApi()
const subjectsApi = useSubjectsApi()
const toast = useToast()

const subjects = ref<Subject[]>([])
const subject = ref('')
const title = ref('')
const kind = ref<'exam' | 'topic'>('exam')
const year = ref<number | undefined>(undefined)
const isPublic = ref(false)
const saving = ref(false)
const errorMessage = ref('')

const kindItems = [
  { label: 'Полный вариант', value: 'exam' },
  { label: 'Подборка', value: 'topic' }
]

const subjectItems = computed(() =>
  subjects.value.map(item => ({ label: item.name, value: item.code }))
)

watch(open, async (value) => {
  if (!value) {
    return
  }
  title.value = ''
  kind.value = 'exam'
  year.value = undefined
  isPublic.value = false
  errorMessage.value = ''
  if (!subjects.value.length) {
    try {
      subjects.value = await subjectsApi.list()
    } catch (err) {
      errorMessage.value = apiErrorMessage(err, 'Не удалось загрузить предметы')
    }
  }
  subject.value = subjects.value[0]?.code ?? ''
})

async function save() {
  if (!subject.value) {
    errorMessage.value = 'Выберите предмет'
    return
  }
  if (!title.value.trim()) {
    errorMessage.value = 'Укажите название варианта'
    return
  }
  saving.value = true
  errorMessage.value = ''
  try {
    const created = await api.createVariant({
      subject: subject.value,
      title: title.value.trim(),
      kind: kind.value,
      year: year.value ?? null,
      is_public: isPublic.value
    })
    toast.add({ title: `Вариант «${created.title}» создан`, color: 'success' })
    open.value = false
    emit('created', created.id)
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось создать вариант')
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <UModal
    v-model:open="open"
    title="Новый вариант"
    description="Создайте пустой вариант и добавьте в него задания конструктором."
    :ui="{ content: 'sm:max-w-lg' }"
  >
    <template #body>
      <div class="space-y-4">
        <UAlert
          v-if="errorMessage"
          color="error"
          variant="subtle"
          icon="i-lucide-triangle-alert"
          :description="errorMessage"
        />

        <UFormField
          label="Предмет"
          name="subject"
          required
        >
          <USelect
            v-model="subject"
            :items="subjectItems"
            icon="i-lucide-book-marked"
            class="w-full"
          />
        </UFormField>

        <UFormField
          label="Название"
          name="title"
          required
        >
          <UInput
            v-model="title"
            placeholder="Например, «Демо-вариант ЕГЭ»"
            icon="i-lucide-heading"
            class="w-full"
          />
        </UFormField>

        <div class="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <UFormField
            label="Тип"
            name="kind"
          >
            <USelect
              v-model="kind"
              :items="kindItems"
              class="w-full"
            />
          </UFormField>

          <UFormField
            label="Год (необязательно)"
            name="year"
          >
            <UInput
              v-model.number="year"
              type="number"
              min="2000"
              max="2100"
              class="w-full"
            />
          </UFormField>
        </div>

        <UCheckbox
          v-model="isPublic"
          label="Доступен другим преподавателям"
          description="Публичные варианты видят все учителя предмета в разделе «Общие»."
        />
      </div>
    </template>

    <template #footer>
      <div class="flex w-full items-center justify-end gap-2">
        <UButton
          label="Отмена"
          color="neutral"
          variant="ghost"
          @click="open = false"
        />
        <UButton
          label="Создать"
          icon="i-lucide-plus"
          color="primary"
          :loading="saving"
          @click="save"
        />
      </div>
    </template>
  </UModal>
</template>
