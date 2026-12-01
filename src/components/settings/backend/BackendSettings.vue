<template>
  <div class="space-y-5 text-sm">
    <section aria-labelledby="listener-settings" class="space-y-2">
      <h2 id="listener-settings" class="text-base font-semibold">{{ t('settingsSectionNetworkListening') }}</h2>
      <p v-if="!configs" role="status">{{ t('managedCoreUnavailable') }}</p>
      <div v-else class="settings-grid">
        <div v-if="configs.mode" class="setting-item">
          <span class="setting-item-label">{{ t('runtimeMode') }}</span>
          <span>{{ configs.mode }}</span>
        </div>
        <SettingItem :setting-key="k.ports" class="py-3">
          <div class="w-full space-y-2">
            <p class="font-medium">{{ t('ports') }}</p>
            <BackendPortsGrid />
          </div>
        </SettingItem>
        <SettingItem v-if="configs.tun" :setting-key="k.tunMode">
          <span class="setting-item-label">{{ t('tunMode') }}</span>
          <span>{{ stateLabel(configs.tun.enable) }}</span>
        </SettingItem>
        <SettingItem v-if="configs.tun?.stack" :setting-key="k.tunStack">
          <span class="setting-item-label">{{ t('tunStack') }}</span>
          <span>{{ configs.tun.stack }}</span>
        </SettingItem>
        <SettingItem :setting-key="k.allowLan">
          <span class="setting-item-label">{{ t('allowLan') }}</span>
          <span>{{ stateLabel(configs['allow-lan']) }}</span>
        </SettingItem>
      </div>
    </section>

    <SettingItem
      v-if="can('dnsQuery') || can('dnsCache') || can('dnsLog') || can('dnsRules')"
      :setting-key="k.DNSQuery"
      class="settings-grid"
    >
      <DnsDiagnostics />
    </SettingItem>

    <PageSettings v-if="actions.length" :route-name="ROUTE_NAME.networkSettings">
      <div class="space-y-2">
        <button
          v-for="action in actions"
          :key="action.key"
          type="button"
          class="btn min-h-11 w-full justify-start"
          :disabled="action.running"
          @click="action.run"
        >
          <component :is="action.icon" class="size-4" aria-hidden="true" />
          {{ t(action.label) }}
        </button>
      </div>
    </PageSettings>
  </div>
</template>

<script setup lang="ts">
import { can } from '@/assembly/backend'
import { configs } from '@/assembly/config'
import PageSettings from '@/components/sidebar/PageSettings.vue'
import BackendPortsGrid from '@/components/settings/backend/BackendPortsGrid.vue'
import DnsDiagnostics from '@/components/settings/backend/DnsDiagnostics.vue'
import SettingItem from '@/components/settings/SettingItem.vue'
import { BACKEND_ITEM_KEYS as k } from '@/config/settings-items'
import { ROUTE_NAME } from '@/constant'
import { backendActions } from '@/helper/backend-actions'
import { isSettingVisible } from '@/helper/settings'
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'

const { t } = useI18n()
const stateLabel = (enabled: boolean) => t(enabled ? 'managedSubscriptionEnabled' : 'managedSubscriptionDisabled')
const actions = computed(() => backendActions.value.filter((action) => isSettingVisible(action.key)))
</script>
