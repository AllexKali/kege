<template>
  <div class="min-h-screen flex flex-col bg-default">
    <header class="border-b border-default sticky top-0 z-50 bg-default/75 backdrop-blur">
      <UContainer class="flex h-16 items-center justify-between gap-4">
        <NuxtLink
          to="/"
          class="flex items-center gap-2"
          aria-label="КЕГЭ"
        >
          <AppLogo />
        </NuxtLink>

        <div class="flex items-center gap-2">
          <UColorModeButton />
          <UButton
            to="/login"
            label="Войти"
            icon="i-lucide-log-in"
            color="primary"
          />
        </div>
      </UContainer>
    </header>

    <main class="flex-1">
      <slot />
    </main>

    <footer class="border-t border-default py-6 mt-12">
      <UContainer class="flex flex-col sm:flex-row items-center justify-between gap-2 text-sm text-muted">
        <p>© {{ new Date().getFullYear() }} КЕГЭ — платформа подготовки к ЕГЭ по информатике</p>
        <p>Данные: варианты с kompege.ru</p>
      </UContainer>
      <UContainer class="flex flex-col sm:flex-row items-center justify-between gap-2 text-sm text-muted">
        <p>© {{ new Date().getFullYear() }} Найденов Александр Николаевич</p>
        <p>alexandr@naidyonov.ru</p>
        <p>г. Ярославль</p>
      </UContainer>
    </footer>
  </div>
</template>
