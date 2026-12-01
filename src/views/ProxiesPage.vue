<template>
  <ManagedProxySelection
    v-if="panelOwnsRouting"
    :key="activeUuid"
  />
  <main
    v-else
    class="mx-auto w-full max-w-5xl space-y-3 px-4 pt-4 pb-24 sm:px-6 lg:pb-6"
  >
    <h1 class="text-2xl font-semibold">{{ t('managedChooseProxyNode') }}</h1>
    <p role="status">{{ t(statusText) }}</p>
    <RouterLink
      v-if="!checkingPanel"
      class="btn min-h-11"
      :to="{ name: ROUTE_NAME.exits }"
    >
      {{ t('exits') }}
    </RouterLink>
    <PageSettings v-if="legacyReady" :route-name="ROUTE_NAME.proxies">
      <label class="flex min-h-11 items-center justify-between gap-3">
        {{ t('managedAutoFallback') }}
        <input
          type="checkbox"
          switch
          role="switch"
          class="toggle shrink-0"
          :checked="managedAutoFallback"
          :disabled="managedPolicySaving"
          @change="changeLegacyMode"
        />
      </label>
    </PageSettings>
  </main>
</template>

<script setup lang="ts">
import {
  managedAutoFallback,
  managedPolicyAvailable,
  managedPolicyLoadFailed,
  managedPolicySaving,
  panelOwnsRouting,
  setManagedAutoFallback,
} from '@/assembly/managed-policy'
import ManagedProxySelection from '@/components/managed/ManagedProxySelection.vue'
import PageSettings from '@/components/sidebar/PageSettings.vue'
import { ROUTE_NAME } from '@/constant'
import { isManagedBackend } from '@/helper/managed-core'
import { notifyRequestError } from '@/helper/request-error'
import { activeBackend, activeUuid } from '@/store/setup'
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'

const { t } = useI18n()
const checkingPanel = computed(
  () =>
    isManagedBackend(activeBackend.value) &&
    !managedPolicyAvailable.value &&
    !managedPolicyLoadFailed.value,
)
const legacyReady = computed(
  () => isManagedBackend(activeBackend.value) && managedPolicyAvailable.value && !panelOwnsRouting.value,
)

async function changeLegacyMode(event: Event) {
  const input = event.currentTarget as HTMLInputElement
  const enabled = input.checked
  input.checked = managedAutoFallback.value
  try {
    await setManagedAutoFallback(enabled)
  } catch (error) {
    notifyRequestError(error)
  }
}

const statusText = computed(() => {
  if (checkingPanel.value) return 'managedCoreWorking'
  if (managedPolicyLoadFailed.value) return 'managedCoreUnavailable'
  return 'managedProxyBackendRequired'
})
</script>
