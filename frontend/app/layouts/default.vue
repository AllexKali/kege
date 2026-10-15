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

    <SiteFooter />
  </div>
</template>
