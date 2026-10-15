<template>
  <footer class="border-t border-default py-6 mt-12">
    <UContainer class="flex flex-col sm:flex-row items-center justify-between gap-2 text-sm text-muted">
      <p>© {{ year }} КЕГЭ — платформа подготовки к ЕГЭ по информатике</p>
      <p>Данные: варианты с kompege.ru</p>
    </UContainer>
    <UContainer class="flex flex-col sm:flex-row items-center justify-between gap-2 text-sm text-muted">
      <p>© {{ year }} Найденов Александр Николаевич</p>
      <p>alexandr@naidyonov.ru</p>
      <p>г. Ярославль</p>
    </UContainer>
  </footer>
</template>

<script setup lang="ts">
const year = new Date().getFullYear()
</script>
