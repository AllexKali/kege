<script setup lang="ts">
useHead({
  meta: [
    { name: 'viewport', content: 'width=device-width, initial-scale=1' }
  ],
  htmlAttrs: {
    lang: 'ru'
  }
})

useSeoMeta({
  titleTemplate: titleChunk => titleChunk ? `${titleChunk} · КЕГЭ` : 'КЕГЭ — платформа подготовки',
  description: 'Тренировочная платформа ЕГЭ по информатике: варианты с kompege.ru, группы, назначения и автоматическая проверка.'
})
</script>

<template>
  <UApp>
    <NuxtLayout>
      <NuxtPage />
    </NuxtLayout>
  </UApp>
</template>
