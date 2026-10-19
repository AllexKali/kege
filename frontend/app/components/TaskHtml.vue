<script setup lang="ts">
/**
 * Рендер HTML задания или условия: санитайзинг + подстановка медиа собственного
 * хранилища (`/api/v1/media/{id}`) через авторизованные `blob:`-ссылки.
 */
const props = defineProps<{ html: string | null | undefined }>()

const safe = computed(() => renderTaskHtml(props.html))
const resolved = useResolvedHtml(safe)
</script>

<template>
  <!-- Содержимое приходит из внешних источников и из конструктора: очищается. -->
  <!-- eslint-disable vue/no-v-html -->
  <span v-html="resolved" />
  <!-- eslint-enable vue/no-v-html -->
</template>
