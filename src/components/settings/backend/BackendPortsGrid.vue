<template>
  <dl class="grid grid-cols-[repeat(auto-fit,minmax(min(100%,7rem),1fr))] gap-2">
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
import { useI18n } from 'vue-i18n'

const { t } = useI18n()
const ports = [
  { label: 'mixedPort', key: 'mixed-port' },
  { label: 'httpPort', key: 'port' },
  { label: 'socksPort', key: 'socks-port' },
  { label: 'redirPort', key: 'redir-port' },
  { label: 'tproxyPort', key: 'tproxy-port' },
] as const
</script>
