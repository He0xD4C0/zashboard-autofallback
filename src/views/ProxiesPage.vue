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
  </main>
</template>

<script setup lang="ts">
import {
  managedPolicyAvailable,
  managedPolicyLoadFailed,
  panelOwnsRouting,
} from '@/assembly/managed-policy'
import ManagedProxySelection from '@/components/managed/ManagedProxySelection.vue'
import { ROUTE_NAME } from '@/constant'
import { isManagedBackend } from '@/helper/managed-core'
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

const statusText = computed(() => {
  if (checkingPanel.value) return 'managedCoreWorking'
  if (managedPolicyLoadFailed.value) return 'managedCoreUnavailable'
  return 'managedProxyBackendRequired'
})
</script>
