<script setup lang="ts">
/** Блок кода с подсветкой синтаксиса авторского решения и ответов ученика. */
import { highlightCode } from '~/utils/highlightCode'

const props = withDefaults(defineProps<{
  code: string | null | undefined
  language?: string | null
  class?: string
}>(), {
  language: null,
  class: ''
})

const highlighted = computed(() => highlightCode(props.code, props.language))
</script>

<template>
  <!-- eslint-disable vue/no-v-html -->
  <pre
    class="hljs overflow-auto rounded-lg border border-default bg-elevated p-3 text-xs leading-relaxed text-toned"
    :class="props.class"
  ><code v-html="highlighted" /></pre>
  <!-- eslint-enable vue/no-v-html -->
</template>

<style scoped>
.hljs :deep(.hljs-keyword),
.hljs :deep(.hljs-selector-tag),
.hljs :deep(.hljs-literal),
.hljs :deep(.hljs-built_in) {
  color: #38bdf8;
}

.hljs :deep(.hljs-string),
.hljs :deep(.hljs-attr),
.hljs :deep(.hljs-template-tag),
.hljs :deep(.hljs-addition) {
  color: #fbbf24;
}

.hljs :deep(.hljs-number),
.hljs :deep(.hljs-symbol),
.hljs :deep(.hljs-bullet) {
  color: #f472b6;
}

.hljs :deep(.hljs-comment),
.hljs :deep(.hljs-quote) {
  color: #94a3b8;
  font-style: italic;
}

.hljs :deep(.hljs-title),
.hljs :deep(.hljs-function),
.hljs :deep(.hljs-section) {
  color: #a78bfa;
}

.hljs :deep(.hljs-type),
.hljs :deep(.hljs-class .hljs-title),
.hljs :deep(.hljs-params) {
  color: #34d399;
}
</style>
