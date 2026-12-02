<template>
  <dl class="grid grid-cols-[repeat(auto-fit,minmax(min(100%,7rem),1fr))] gap-2">
    <div class="rounded-box bg-base-200/50 col-span-full min-w-0 space-y-1 p-3">
      <dt class="text-base-content/75 text-xs">{{ t('mixedPort') }}</dt>
      <dd class="space-y-3">
        <div class="flex flex-wrap items-baseline gap-x-2">
          <span class="font-medium tabular-nums">{{ configs?.['mixed-port'] || '—' }}</span>
          <span class="text-base-content/75 text-xs">{{ t('mixedProxyCorePort') }}</span>
        </div>
        <MixedProxyAccess
          v-if="configs?.['mixed-port'] && mixedPublication && !mixedPublication.wildcard"
          :address="mixedPublication.address"
          :port="mixedPublication.port"
        />
      </dd>
    </div>
    <div
      v-for="port in ports"
      :key="port.key"
      class="rounded-box bg-base-200/50 space-y-1 p-3"
    >
      <dt class="text-base-content/75 text-xs">{{ t(port.label) }}</dt>
      <dd class="font-medium tabular-nums">{{ configs?.[port.key] || '—' }}</dd>
    </div>
  </dl>
</template>

<script setup lang="ts">
import { configs } from '@/assembly/config'
import MixedProxyAccess from '@/components/settings/backend/MixedProxyAccess.vue'
import type { MixedPortPublication } from '@/types/managed-panel'
import { useI18n } from 'vue-i18n'

defineProps<{ mixedPublication?: MixedPortPublication }>()

const { t } = useI18n()
const ports = [
  { label: 'httpPort', key: 'port' },
  { label: 'socksPort', key: 'socks-port' },
  { label: 'redirPort', key: 'redir-port' },
  { label: 'tproxyPort', key: 'tproxy-port' },
] as const
</script>
