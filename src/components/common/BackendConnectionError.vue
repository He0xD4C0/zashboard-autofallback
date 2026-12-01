<template>
  <Transition name="connection-error">
    <div
      v-if="visible"
      class="bg-base-200/80 fixed inset-0 z-[100000] flex items-center justify-center overflow-auto p-4 backdrop-blur-sm"
    >
      <section
        class="border-base-border bg-base-100 flex w-96 max-w-full flex-col gap-3 rounded-xl border px-6 py-5 shadow-lg"
        aria-labelledby="core-connection-heading"
      >
        <h1
          id="core-connection-heading"
          class="flex items-center gap-3 text-base font-semibold"
        >
          <span
            class="bg-error/10 text-error grid size-10 shrink-0 place-items-center rounded-lg"
            aria-hidden="true"
          >
            <ExclamationTriangleIcon class="size-5" />
          </span>
          {{ $t('backendUnreachable') }}
        </h1>
        <p
          class="bg-error/10 text-error rounded-lg px-3 py-2 text-sm leading-5 wrap-anywhere"
          role="status"
        >
          {{ detail || $t('backendConnectionFailed') }}
        </p>

        <button
          type="button"
          class="btn btn-primary min-h-11 w-full"
          :disabled="isRetrying"
          @click="retry"
        >
          <span
            v-if="isRetrying"
            class="loading loading-spinner loading-xs"
            aria-hidden="true"
          />
          {{ isRetrying ? $t('backendConnecting') : $t('retry') }}
        </button>
        <RouterLink
          :to="{ name: 'managed-core' }"
          class="btn btn-ghost min-h-11"
        >
          {{ $t('managedCore') }}
        </RouterLink>
        <button
          type="button"
          class="btn btn-ghost min-h-11"
          @click="returnToLocalSignIn"
        >
          {{ $t('signIn') }}
        </button>
      </section>
    </div>
  </Transition>
</template>

<script setup lang="ts">
import { startBackendSession } from '@/assembly/session'
import { backendProbe } from '@/assembly/version'
import { ROUTE_NAME } from '@/constant'
import { describeConnectionError } from '@/helper/connectivity'
import { returnToLocalSignIn } from '@/helper/local-sign-in'
import { getBackendProbeUrl } from '@/helper/utils'
import { activeBackend, activeUuid } from '@/store/setup'
import { ExclamationTriangleIcon } from '@heroicons/vue/24/outline'
import { computed, ref, watch } from 'vue'
import { useRoute } from 'vue-router'

const route = useRoute()
const detail = ref('')
const failed = ref(false)
const probe = computed(() =>
  backendProbe.value?.uuid === activeUuid.value ? backendProbe.value : undefined,
)
const isRetrying = computed(() => probe.value?.status === 'probing')
const visible = computed(
  () =>
    failed.value &&
    !!activeBackend.value &&
    route.name !== ROUTE_NAME.setup &&
    route.name !== 'managed-core',
)

watch(
  () => probe.value?.status,
  (status) => {
    if (status === 'failed') failed.value = true
    if (status === 'connected' || status === undefined) failed.value = false
  },
  { immediate: true },
)

watch(
  probe,
  async (value, _, onCleanup) => {
    const backend = activeBackend.value
    if (!value || !backend || value.status === 'connected') {
      detail.value = ''
      return
    }
    if (value.status !== 'failed') return

    const controller = new AbortController()
    onCleanup(() => controller.abort())
    const described = await describeConnectionError(
      value.message,
      getBackendProbeUrl(backend),
      controller.signal,
    )
    if (!controller.signal.aborted) detail.value = described
  },
  { immediate: true },
)

const retry = () => startBackendSession()
</script>

<style scoped>
.connection-error-enter-active,
.connection-error-leave-active {
  transition: opacity 0.2s ease;
}

.connection-error-enter-from,
.connection-error-leave-to {
  opacity: 0;
}
</style>
