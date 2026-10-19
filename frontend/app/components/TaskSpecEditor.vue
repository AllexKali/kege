<script setup lang="ts">
/**
 * Динамический редактор `answer_spec` по типу ответа (Этап 3, ТЗ раздел 8).
 *
 * Разметка зависит от `answer_type`: у matching — строки и варианты, у
 * extended — подполя и т.д. Значение хранится как `Record<string, unknown>` и
 * уходит в `TaskCreate.answer_spec` без преобразований.
 */
import { computed } from 'vue'

import { taskAnswerTypeLabel } from '../utils/taskSpec'

const props = defineProps<{
  modelValue: Record<string, unknown> | null
  answerType: string
}>()

const emit = defineEmits<{
  'update:modelValue': [value: Record<string, unknown> | null]
}>()

const spec = computed(() => (props.modelValue ?? {}) as Record<string, unknown>)

function set<K extends string>(key: K, value: unknown) {
  emit('update:modelValue', { ...spec.value, [key]: value })
}

function listValue(key: string): string[] {
  const raw = spec.value[key]
  return Array.isArray(raw) ? raw.map(item => String(item)) : []
}

function setList(key: string, values: string[]) {
  emit('update:modelValue', { ...spec.value, [key]: values })
}

function addListItem(key: string) {
  setList(key, [...listValue(key), ''])
}

function updateListItem(key: string, index: number, value: string) {
  const next = [...listValue(key)]
  next[index] = value
  setList(key, next)
}

function removeListItem(key: string, index: number) {
  setList(
    key,
    listValue(key).filter((_, filterIndex) => filterIndex !== index)
  )
}

const typeLabel = computed(() => taskAnswerTypeLabel(props.answerType))
</script>

<template>
  <div class="space-y-4">
    <!-- matching / gap_table -->
    <template v-if="answerType === 'matching' || answerType === 'gap_table'">
      <p class="text-xs text-muted">
        {{ answerType === 'matching' ? 'Каждой строке — один вариант из списка.' : 'Каждому пропуску — один вариант из общего перечня.' }}
      </p>

      <UFormField :label="answerType === 'matching' ? 'Метки строк' : 'Метки пропусков'">
        <div class="space-y-2">
          <div
            v-for="(_, index) in listValue('rows').length ? listValue('rows') : listValue('cells')"
            :key="index"
            class="flex items-center gap-2"
          >
            <UInput
              :model-value="(answerType === 'matching' ? listValue('rows') : listValue('cells'))[index]"
              class="w-40"
              @update:model-value="updateListItem(answerType === 'matching' ? 'rows' : 'cells', index, $event)"
            />
            <UButton
              icon="i-lucide-trash-2"
              color="error"
              variant="ghost"
              size="sm"
              :aria-label="`Удалить строку ${index + 1}`"
              @click="removeListItem(answerType === 'matching' ? 'rows' : 'cells', index)"
            />
          </div>
          <UButton
            label="Добавить строку"
            icon="i-lucide-plus"
            color="neutral"
            variant="outline"
            size="sm"
            @click="addListItem(answerType === 'matching' ? 'rows' : 'cells')"
          />
        </div>
      </UFormField>

      <UFormField label="Варианты ответа">
        <div class="space-y-2">
          <div
            v-for="(_, index) in listValue('options')"
            :key="index"
            class="flex items-center gap-2"
          >
            <UInput
              :model-value="listValue('options')[index]"
              class="w-full"
              :placeholder="`Вариант ${index + 1}`"
              @update:model-value="updateListItem('options', index, $event)"
            />
            <UButton
              icon="i-lucide-trash-2"
              color="error"
              variant="ghost"
              size="sm"
              :aria-label="`Удалить вариант ${index + 1}`"
              @click="removeListItem('options', index)"
            />
          </div>
          <UButton
            label="Добавить вариант"
            icon="i-lucide-plus"
            color="neutral"
            variant="outline"
            size="sm"
            @click="addListItem('options')"
          />
        </div>
      </UFormField>

      <UFormField label="Правильный ответ (цифры по позициям)">
        <UInput
          :model-value="String(spec.key ?? '')"
          placeholder="Например, 23"
          @update:model-value="set('key', $event)"
        />
      </UFormField>

      <UCheckbox
        v-if="answerType === 'matching'"
        :model-value="Boolean(spec.allow_repeats)"
        label="Повторы цифр разрешены"
        description="В обществознании варианты могут повторяться."
        @update:model-value="set('allow_repeats', $event)"
      />
    </template>

    <!-- sequence_order -->
    <template v-else-if="answerType === 'sequence_order'">
      <p class="text-xs text-muted">
        Перечислите элементы в правильном порядке.
      </p>
      <UFormField label="Элементы">
        <div class="space-y-2">
          <div
            v-for="(_, index) in listValue('items')"
            :key="index"
            class="flex items-center gap-2"
          >
            <UInput
              :model-value="listValue('items')[index]"
              class="w-full"
              @update:model-value="updateListItem('items', index, $event)"
            />
            <UButton
              icon="i-lucide-trash-2"
              color="error"
              variant="ghost"
              size="sm"
              :aria-label="`Удалить элемент ${index + 1}`"
              @click="removeListItem('items', index)"
            />
          </div>
          <UButton
            label="Добавить элемент"
            icon="i-lucide-plus"
            color="neutral"
            variant="outline"
            size="sm"
            @click="addListItem('items')"
          />
        </div>
      </UFormField>
      <UFormField label="Правильный порядок (цифры)">
        <UInput
          :model-value="String(spec.key ?? '')"
          placeholder="Например, 312"
          @update:model-value="set('key', $event)"
        />
      </UFormField>
    </template>

    <!-- multi_select -->
    <template v-else-if="answerType === 'multi_select'">
      <UFormField label="Варианты">
        <div class="space-y-2">
          <div
            v-for="(_, index) in listValue('options')"
            :key="index"
            class="flex items-center gap-2"
          >
            <UInput
              :model-value="listValue('options')[index]"
              class="w-full"
              @update:model-value="updateListItem('options', index, $event)"
            />
            <UButton
              icon="i-lucide-trash-2"
              color="error"
              variant="ghost"
              size="sm"
              :aria-label="`Удалить вариант ${index + 1}`"
              @click="removeListItem('options', index)"
            />
          </div>
          <UButton
            label="Добавить вариант"
            icon="i-lucide-plus"
            color="neutral"
            variant="outline"
            size="sm"
            @click="addListItem('options')"
          />
        </div>
      </UFormField>
      <UFormField label="Правильные варианты (цифры)">
        <UInput
          :model-value="String(spec.key ?? '')"
          placeholder="Например, 13"
          @update:model-value="set('key', $event)"
        />
      </UFormField>
      <UCheckbox
        :model-value="Boolean(spec.reveal_count)"
        label="Показывать ученику число верных ответов"
        @update:model-value="set('reveal_count', $event)"
      />
    </template>

    <!-- short_text -->
    <template v-else-if="answerType === 'short_text'">
      <UFormField label="Допустимые ответы (по одному на строку)">
        <div class="space-y-2">
          <div
            v-for="(_, index) in listValue('accepted')"
            :key="index"
            class="flex items-center gap-2"
          >
            <UInput
              :model-value="listValue('accepted')[index]"
              class="w-full"
              @update:model-value="updateListItem('accepted', index, $event)"
            />
            <UButton
              icon="i-lucide-trash-2"
              color="error"
              variant="ghost"
              size="sm"
              :aria-label="`Удалить вариант ${index + 1}`"
              @click="removeListItem('accepted', index)"
            />
          </div>
          <UButton
            label="Добавить вариант"
            icon="i-lucide-plus"
            color="neutral"
            variant="outline"
            size="sm"
            @click="addListItem('accepted')"
          />
        </div>
      </UFormField>
      <UFormField label="Режим проверки">
        <USelect
          :model-value="String(spec.mode ?? 'lenient')"
          :items="[
            { value: 'lenient', label: 'Мягкий (допускаются цифры)' },
            { value: 'strict', label: 'Строгий (числа словами)' }
          ]"
          @update:model-value="set('mode', $event)"
        />
      </UFormField>
    </template>

    <!-- extended -->
    <template v-else-if="answerType === 'extended'">
      <p class="text-xs text-muted">
        Опишите подполя развёрнутого ответа (Часть 2). Проверка — вручную по критериям.
      </p>
      <div class="space-y-2">
        <div
          v-for="(_, index) in (spec.fields as Array<Record<string, unknown>> | null) ?? []"
          :key="index"
          class="flex flex-wrap items-center gap-2 rounded-md border border-default p-2"
        >
          <UInput
            :model-value="String((spec.fields as Array<Record<string, unknown>>)[index]?.label ?? '')"
            label="Подпись"
            class="min-w-40 flex-1"
            @update:model-value="
              const fields = [...((spec.fields as Array<Record<string, unknown>>) ?? [])]
              fields[index] = { ...fields[index], label: $event }
              set('fields', fields)
            "
          />
          <UButton
            icon="i-lucide-trash-2"
            color="error"
            variant="ghost"
            size="sm"
            :aria-label="`Удалить подполе ${index + 1}`"
            @click="
              const fields = [...((spec.fields as Array<Record<string, unknown>>) ?? [])]
              fields.splice(index, 1)
              set('fields', fields)
            "
          />
        </div>
        <UButton
          label="Добавить подполе"
          icon="i-lucide-plus"
          color="neutral"
          variant="outline"
          size="sm"
          @click="set('fields', [...((spec.fields as Array<Record<string, unknown>>) ?? []), { label: '', type: 'text', max_length: null }])"
        />
      </div>
    </template>

    <!-- text / table -->
    <template v-else>
      <p class="text-xs text-muted">
        Тип «{{ typeLabel }}» не требует дополнительной разметки ответа.
      </p>
    </template>
  </div>
</template>
