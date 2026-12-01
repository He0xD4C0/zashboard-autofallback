<template>
  <main
    class="bg-base-200/50 grid h-full w-full items-start justify-items-center overflow-y-auto p-4 sm:items-center"
  >
    <section
      class="border-base-border bg-base-100 w-full max-w-sm rounded-xl border p-6"
      aria-labelledby="sign-in-heading"
    >
      <h1
        id="sign-in-heading"
        class="text-xl font-semibold"
      >
        {{ t('signIn') }}
      </h1>

      <form
        class="mt-5 space-y-4"
        method="post"
        @submit.prevent="handleSubmit"
      >
        <div class="space-y-2">
          <label
            for="current-password"
            class="block text-sm font-medium"
            >{{ t('password') }}</label
          >
          <div class="relative">
            <input
              id="current-password"
              ref="passwordInput"
              name="password"
              :type="showPassword ? 'text' : 'password'"
              autocomplete="current-password"
              enterkeyhint="go"
              autocapitalize="off"
              spellcheck="false"
              class="input min-h-11 w-full pe-12"
              :class="{ 'input-error': badPassword }"
              :aria-describedby="badPassword ? 'sign-in-error' : undefined"
              :aria-invalid="badPassword"
              :readonly="isSubmitting"
              @input="error = ''"
              required
            />
            <button
              type="button"
              class="btn btn-ghost absolute inset-y-0 end-0 min-h-11 min-w-11"
              :aria-label="t(showPassword ? 'hidePassword' : 'showPassword')"
              aria-controls="current-password"
              @click="showPassword = !showPassword"
            >
              <EyeSlashIcon
                v-if="showPassword"
                class="size-5"
                aria-hidden="true"
              />
              <EyeIcon
                v-else
                class="size-5"
                aria-hidden="true"
              />
            </button>
          </div>
        </div>
        <p
          v-if="error"
          id="sign-in-error"
          class="text-error text-sm"
          role="alert"
        >
          {{ t(error) }}
        </p>
        <button
          type="submit"
          class="btn btn-primary min-h-11 w-full"
          :disabled="isSubmitting"
        >
          <span
            v-if="isSubmitting"
            class="loading loading-spinner loading-xs"
            aria-hidden="true"
          />
          {{ t(isSubmitting ? 'backendConnecting' : 'signIn') }}
        </button>
      </form>

      <div class="border-base-border mt-4 flex border-t pt-3">
        <LanguageSelect />
      </div>
    </section>
  </main>
</template>

<script setup lang="ts">
import LanguageSelect from '@/components/settings/general/LanguageSelect.vue'
import { ROUTE_NAME } from '@/constant'
import { syncSettingsFromCore } from '@/helper/auto-import-settings'
import { managedCoreUrl, setupDestination } from '@/helper/managed-core'
import { signInToLocalCore } from '@/store/setup'
import { EyeIcon, EyeSlashIcon } from '@heroicons/vue/24/outline'
import { computed, nextTick, onScopeDispose, ref, useTemplateRef } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute, useRouter } from 'vue-router'

const { t } = useI18n()
const route = useRoute()
const router = useRouter()

const passwordInput = useTemplateRef<HTMLInputElement>('passwordInput')
const showPassword = ref(false)
const isSubmitting = ref(false)
const error = ref('')
const badPassword = computed(() => error.value === 'diagnosisUnauthorized')
let pending: AbortController | undefined

onScopeDispose(() => pending?.abort())

async function handleSubmit(event: SubmitEvent) {
  if (isSubmitting.value || !(event.currentTarget instanceof HTMLFormElement)) return
  const enteredPassword = new FormData(event.currentTarget).get('password')
  if (typeof enteredPassword !== 'string' || !enteredPassword) return

  isSubmitting.value = true
  error.value = ''
  const controller = new AbortController()
  pending = controller
  let timedOut = false
  const timer = window.setTimeout(() => {
    timedOut = true
    controller.abort()
  }, 10000)

  try {
    const response = await fetch(managedCoreUrl, {
      headers: { Authorization: `Bearer ${enteredPassword}` },
      cache: 'no-store',
      redirect: 'error',
      signal: controller.signal,
    })

    if (controller.signal.aborted) return
    if (response.status === 401) {
      error.value = 'diagnosisUnauthorized'
      return
    }

    const status = (await response.json())?.status
    if (controller.signal.aborted) return
    if (!response.ok || typeof status !== 'string') {
      error.value = 'managedCoreUnavailable'
      return
    }

    const destination = router.resolve(setupDestination(route.query))
    signInToLocalCore(enteredPassword)

    if (status !== 'running' && destination.name !== ROUTE_NAME.managedCore) {
      await router.replace({
        name: ROUTE_NAME.managedCore,
        query: {
          returnTo:
            typeof destination.name === 'string' ? destination.name : ROUTE_NAME.diagnostics,
          returnHash: destination.hash || undefined,
          returnSetting:
            typeof destination.query.setting === 'string' ? destination.query.setting : undefined,
        },
      })
    } else {
      await router.replace(destination)
      if (status === 'running') {
        void syncSettingsFromCore().catch((failure) =>
          console.error('Failed to sync settings after sign-in:', failure),
        )
      }
    }
  } catch {
    if (!controller.signal.aborted || timedOut) {
      error.value = timedOut ? 'diagnosisTimeout' : 'managedCoreUnavailable'
    }
  } finally {
    window.clearTimeout(timer)
    pending = undefined
    isSubmitting.value = false
    if (badPassword.value) {
      await nextTick()
      passwordInput.value?.focus()
      passwordInput.value?.select()
    }
  }
}
</script>
