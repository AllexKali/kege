<script setup lang="ts">
import type {
  GroupResponse,
  StudentCategory,
  StudentPaymentType,
  StudentProfile,
  StudentProfileUpdate,
  StudentSource
} from '~/types/api'

/**
 * Кабинет репетитора: откуда пришёл ученик, «мой студент» или частный,
 * и на каких условиях идёт оплата.
 */
const open = defineModel<boolean>('open', { default: false })

const props = withDefaults(defineProps<{
  student: { id: string, username: string } | null
  groups?: GroupResponse[]
}>(), {
  groups: () => []
})

const emit = defineEmits<{ saved: [] }>()

const api = useUsersApi()
const toast = useToast()

const loading = ref(false)
const saving = ref(false)
const creatingSource = ref(false)
const errorMessage = ref('')

const sources = ref<StudentSource[]>([])
const category = ref<StudentCategory>('regular')
const sourceId = ref<number | undefined>(undefined)
const sourceNote = ref('')
const privateBasis = ref('')
const paymentType = ref<StudentPaymentType | undefined>(undefined)
const paymentNote = ref('')
const privateGroupId = ref<number | undefined>(undefined)

const categoryItems: { label: string, value: StudentCategory }[] = [
  { label: 'Мой студент', value: 'regular' },
  { label: 'Частный ученик', value: 'private' }
]

const paymentItems: { label: string, value: StudentPaymentType }[] = [
  { label: 'Оплата за занятие', value: 'per_lesson' },
  { label: 'Абонемент', value: 'subscription' },
  { label: 'Группа частных учеников', value: 'private_group' }
]

const sourceItems = computed(() =>
  sources.value.map(source => ({ label: source.name, value: source.id }))
)

const groupItems = computed(() =>
  props.groups.map(group => ({ label: group.name, value: group.id }))
)

function resetForm() {
  category.value = 'regular'
  sourceId.value = undefined
  sourceNote.value = ''
  privateBasis.value = ''
  paymentType.value = undefined
  paymentNote.value = ''
  privateGroupId.value = undefined
  errorMessage.value = ''
}

function applyProfile(profile: StudentProfile) {
  category.value = profile.category
  sourceId.value = profile.source_id ?? undefined
  sourceNote.value = profile.source_note ?? ''
  privateBasis.value = profile.private_basis ?? ''
  paymentType.value = profile.payment_type ?? undefined
  paymentNote.value = profile.payment_note ?? ''
  privateGroupId.value = profile.private_group_id ?? undefined
}

async function load() {
  if (!props.student) {
    return
  }
  loading.value = true
  errorMessage.value = ''
  try {
    const [profile, sourceList] = await Promise.all([
      api.getProfile(props.student.id),
      api.listSources().catch(() => [] as StudentSource[])
    ])
    sources.value = sourceList
    applyProfile(profile)
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось загрузить профиль ученика')
  } finally {
    loading.value = false
  }
}

watch(open, (value) => {
  if (value) {
    resetForm()
    sources.value = []
    void load()
  }
})

async function createSource(name: string) {
  const trimmed = name.trim()
  if (!trimmed) {
    return
  }
  const existing = sources.value.find(
    source => source.name.toLowerCase() === trimmed.toLowerCase()
  )
  if (existing) {
    sourceId.value = existing.id
    return
  }

  creatingSource.value = true
  try {
    const created = await api.createSource({ name: trimmed })
    sources.value = [...sources.value, created].sort((a, b) => a.name.localeCompare(b.name))
    sourceId.value = created.id
    toast.add({ title: `Источник «${created.name}» добавлен`, color: 'success' })
  } catch (err) {
    toast.add({
      title: 'Не удалось добавить источник',
      description: apiErrorMessage(err),
      color: 'error'
    })
  } finally {
    creatingSource.value = false
  }
}

async function save() {
  if (!props.student) {
    return
  }
  errorMessage.value = ''

  if (category.value === 'private') {
    if (!paymentType.value) {
      errorMessage.value = 'Выберите формат оплаты частного ученика'
      return
    }
    if (paymentType.value === 'private_group' && privateGroupId.value === undefined) {
      errorMessage.value = 'Выберите группу частных учеников'
      return
    }
  }

  const payload: StudentProfileUpdate = {
    category: category.value,
    source_id: sourceId.value ?? null,
    source_note: sourceNote.value.trim() || null,
    private_basis: category.value === 'private' ? (privateBasis.value.trim() || null) : null,
    payment_type: category.value === 'private' ? (paymentType.value ?? null) : null,
    payment_note: category.value === 'private' ? (paymentNote.value.trim() || null) : null,
    private_group_id: category.value === 'private' && paymentType.value === 'private_group'
      ? (privateGroupId.value ?? null)
      : null
  }

  saving.value = true
  try {
    await api.updateProfile(props.student.id, payload)
    toast.add({ title: `Профиль «${props.student.username}» сохранён`, color: 'success' })
    emit('saved')
    open.value = false
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось сохранить профиль ученика')
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <UModal
    v-model:open="open"
    title="Профиль ученика"
    :description="student ? `Кабинет репетитора для «${student.username}».` : undefined"
    :ui="{ content: 'sm:max-w-lg' }"
  >
    <template #body>
      <div
        v-if="loading"
        class="flex items-center justify-center py-12"
      >
        <UIcon
          name="i-lucide-loader-circle"
          class="size-7 animate-spin text-muted"
        />
      </div>

      <form
        v-else
        class="space-y-5"
        @submit.prevent="save"
      >
        <UAlert
          v-if="errorMessage"
          color="error"
          variant="subtle"
          icon="i-lucide-triangle-alert"
          :description="errorMessage"
        />

        <UFormField
          label="Кто этот ученик"
          name="category"
          required
        >
          <URadioGroup
            v-model="category"
            :items="categoryItems"
            orientation="horizontal"
          />
        </UFormField>

        <UFormField
          label="Откуда пришёл"
          name="source"
          hint="необязательно"
          help="Выберите источник или начните вводить название, чтобы создать новый."
        >
          <USelectMenu
            v-model="sourceId"
            :items="sourceItems"
            value-key="value"
            create-item
            :loading="creatingSource"
            placeholder="Школа, рекомендация, соцсети…"
            icon="i-lucide-compass"
            :search-input="{ placeholder: 'Название источника…', variant: 'none' }"
            class="w-full"
            @create="createSource"
          />
        </UFormField>

        <UFormField
          label="Уточнение об источнике"
          name="source_note"
          hint="необязательно"
        >
          <UInput
            v-model="sourceNote"
            placeholder="Например, школа №5, 11А"
            icon="i-lucide-map-pin"
            class="w-full"
          />
        </UFormField>

        <template v-if="category === 'private'">
          <div class="rounded-lg border border-default bg-elevated/50 p-4 space-y-4">
            <div class="flex items-center gap-2">
              <UIcon
                name="i-lucide-user-round"
                class="size-4 text-primary"
              />
              <p class="text-sm font-medium text-highlighted">
                Условия занятий
              </p>
            </div>

            <UFormField
              label="Основание занятий"
              name="private_basis"
              hint="необязательно"
            >
              <UTextarea
                v-model="privateBasis"
                :rows="2"
                placeholder="Например, подготовка к ЕГЭ по договорённости с родителями"
                class="w-full"
              />
            </UFormField>

            <UFormField
              label="Формат оплаты"
              name="payment_type"
              required
            >
              <USelect
                v-model="paymentType"
                :items="paymentItems"
                placeholder="Выберите формат оплаты"
                icon="i-lucide-wallet"
                class="w-full"
              />
            </UFormField>

            <UFormField
              v-if="paymentType === 'private_group'"
              label="Группа частных учеников"
              name="private_group_id"
              required
            >
              <USelect
                v-if="groupItems.length"
                v-model="privateGroupId"
                :items="groupItems"
                placeholder="Выберите группу"
                icon="i-lucide-users-round"
                class="w-full"
              />
              <p
                v-else
                class="text-sm text-muted"
              >
                У вас пока нет групп. Создайте группу на странице «Группы»,
                затем вернитесь в профиль ученика.
              </p>
            </UFormField>

            <UFormField
              label="Заметка об оплате"
              name="payment_note"
              hint="необязательно"
            >
              <UTextarea
                v-model="paymentNote"
                :rows="2"
                placeholder="Например, 8 занятий / 12 000 ₽"
                class="w-full"
              />
            </UFormField>
          </div>
        </template>
      </form>
    </template>

    <template #footer>
      <div class="flex items-center justify-end gap-2 w-full">
        <UButton
          label="Отмена"
          color="neutral"
          variant="ghost"
          @click="open = false"
        />
        <UButton
          label="Сохранить"
          icon="i-lucide-check"
          color="primary"
          :loading="saving"
          :disabled="loading"
          @click="save"
        />
      </div>
    </template>
  </UModal>
</template>
