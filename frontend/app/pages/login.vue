<script setup lang="ts">
definePageMeta({ layout: 'default', public: true })

useHead({ title: 'Вход' })

const auth = useAuth()
const route = useRoute()
const router = useRouter()
const toast = useToast()

const state = reactive({ username: '', password: '' })
const loading = ref(false)
const errorMessage = ref('')
const showPassword = ref(false)

async function onSubmit() {
  errorMessage.value = ''
  if (!state.username || !state.password) {
    errorMessage.value = 'Введите логин и пароль'
    return
  }
  loading.value = true
  try {
    const me = await auth.login(state.username, state.password)
    toast.add({
      title: 'Добро пожаловать!',
      description: me ? `Вы вошли как ${me.username}` : undefined,
      color: 'success'
    })
    const redirect = typeof route.query.redirect === 'string' ? route.query.redirect : '/dashboard'
    await router.push(redirect)
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось войти в систему')
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <UContainer class="flex items-center justify-center py-16 sm:py-24">
    <UCard class="w-full max-w-md">
      <template #header>
        <div class="flex flex-col items-center gap-3 text-center">
          <AppLogo />
          <div>
            <h1 class="text-lg font-semibold text-highlighted">
              Вход в платформу
            </h1>
            <p class="text-sm text-muted">
              Логин и пароль выдаёт преподаватель
            </p>
          </div>
        </div>
      </template>

      <form
        class="space-y-4"
        @submit.prevent="onSubmit"
      >
        <UAlert
          v-if="errorMessage"
          color="error"
          variant="subtle"
          icon="i-lucide-triangle-alert"
          :description="errorMessage"
        />

        <UFormField
          label="Логин"
          name="username"
          required
        >
          <UInput
            v-model="state.username"
            placeholder="ivan_petrov"
            icon="i-lucide-user"
            size="lg"
            autocomplete="username"
            class="w-full"
          />
        </UFormField>

        <UFormField
          label="Пароль"
          name="password"
          required
        >
          <UInput
            v-model="state.password"
            :type="showPassword ? 'text' : 'password'"
            placeholder="••••••••"
            icon="i-lucide-key-round"
            size="lg"
            autocomplete="current-password"
            class="w-full"
          >
            <template #trailing>
              <UButton
                color="neutral"
                variant="ghost"
                :icon="showPassword ? 'i-lucide-eye-off' : 'i-lucide-eye'"
                size="xs"
                class="cursor-pointer"
                :aria-label="showPassword ? 'Скрыть пароль' : 'Показать пароль'"
                @click="showPassword = !showPassword"
              />
            </template>
          </UInput>
        </UFormField>

        <UButton
          type="submit"
          label="Войти"
          icon="i-lucide-log-in"
          color="primary"
          size="lg"
          block
          :loading="loading"
        />
      </form>

      <template #footer>
        <p class="text-xs text-muted text-center">
          Самостоятельная регистрация отсутствует. Аккаунт создаёт учитель или администратор.
        </p>
      </template>
    </UCard>
  </UContainer>
</template>
