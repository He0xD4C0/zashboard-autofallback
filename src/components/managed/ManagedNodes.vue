<template>
  <section class="space-y-3" :aria-labelledby="headingId">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <component :is="primary ? 'h1' : 'h2'" :id="headingId" class="font-semibold"
        :class="{ 'text-2xl': primary }">{{ t(primary ? 'managedChooseProxyNode' : 'managedNodes') }}</component>
      <button type="button" class="btn btn-sm" :disabled="disabled || !state.nodes.length"
        @click="emit('change', { action: 'probe' })">{{ t('managedSubscriptionTestNodes') }}</button>
    </div>
    <dl class="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
      <dt>{{ t('managedActiveNode') }}</dt>
      <dd class="wrap-anywhere">{{ nodeName(state.activeId) }}</dd>
      <dt>{{ t('managedPreferredNode') }}</dt>
      <dd class="wrap-anywhere">{{ nodeName(state.preferredId) }}</dd>
    </dl>
    <div class="flex flex-wrap gap-x-5 gap-y-2">
      <label class="flex items-center gap-2 text-sm">
        <input type="checkbox" class="toggle toggle-sm" role="switch" :checked="state.autoFallback"
          :disabled="disabled" @change="changeMode" />
        {{ t('managedAutoFallback') }}
      </label>
      <label v-if="!state.autoFallback" class="flex items-center gap-2 text-sm">
        <input v-model="disconnect" type="checkbox" class="checkbox checkbox-sm" :disabled="disabled" />
        {{ t('managedDisconnectAfterSwitch') }}
      </label>
    </div>
    <p v-if="state.autoFallback" class="text-sm opacity-70">
      {{ t(primary ? 'managedAutoFallbackDescription' : 'managedProxySelectionLocked') }}
    </p>
    <label v-if="primary && state.nodes.length" class="block max-w-sm">
      <span class="mb-1 block text-sm">{{ t('search') }}</span>
      <input v-model.trim="query" type="search" class="input input-bordered w-full" />
    </label>
    <p v-if="!visibleNodes.length" class="text-sm opacity-70">{{ t('noData') }}</p>
    <ul v-else class="divide-y divide-base-300">
      <li v-for="node in visibleNodes" :key="node.id" class="flex flex-wrap items-center justify-between gap-2 py-2">
        <div class="min-w-0">
          <p class="text-sm font-medium wrap-anywhere">{{ node.name }}</p>
          <p class="text-xs opacity-70">
            <span :class="statusClass(node.health)">{{ t(statusLabels[node.health]) }}</span>
            <span v-if="node.id === state.activeId"> · {{ t('managedActiveNode') }}</span>
            <span v-if="node.id === state.preferredId"> · {{ t('managedPreferredNode') }}</span>
          </p>
          <p v-if="node.latencyMs !== null || node.score !== null || node.lastChecked" class="text-xs opacity-70">
            <span v-if="node.latencyMs !== null" class="mr-2">{{ t('latency') }} {{ node.latencyMs }} ms</span>
            <span v-if="node.score !== null" class="mr-2">{{ t('managedNodeScore', { score: node.score }) }}</span>
            <time v-if="node.lastChecked" :datetime="node.lastChecked">{{ date(node.lastChecked) }}</time>
          </p>
        </div>
        <div class="flex flex-wrap gap-1">
          <button type="button" class="btn" :class="primary ? 'btn-sm min-h-11' : 'btn-xs'" :disabled="disabled"
            @click="emit('change', { action: 'probe', id: node.id })">{{ t('managedTestNode') }}</button>
          <button type="button" class="btn" :class="primary ? 'btn-primary btn-sm min-h-11' : 'btn-xs'"
            :disabled="disabled || state.autoFallback || (state.preferredId === node.id && state.activeId === node.id)"
            @click="emit('change', { action: 'select', id: node.id, disconnect })">{{ t('managedSelectNode') }}</button>
        </div>
      </li>
    </ul>
  </section>
</template>

<script setup lang="ts">
import type { ManagedNode, ManagedNodeChange, ManagedNodesState } from '@/types/managed-panel'
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'

const props = defineProps<{ state: ManagedNodesState; disabled: boolean; primary?: boolean }>()
const emit = defineEmits<{ change: [request: ManagedNodeChange] }>()
const { t, locale } = useI18n()
const headingId = computed(() => props.primary ? 'managed-proxy-nodes-title' : 'managed-nodes-title')
const query = ref('')
const disconnect = ref(false)
const visibleNodes = computed(() => {
  const filter = query.value.toLocaleLowerCase()
  return filter ? props.state.nodes.filter((node) => node.name.toLocaleLowerCase().includes(filter)) : props.state.nodes
})
const statusLabels = {
  unknown: 'diagnosticMissing',
  healthy: 'diagnosticHealthy',
  degraded: 'diagnosticDegraded',
  unhealthy: 'managedNodeUnhealthy',
}

function statusClass(status: ManagedNode['health']) {
  return { 'text-success': status === 'healthy', 'text-warning': status === 'degraded', 'text-error': status === 'unhealthy' }
}

function nodeName(id: string | null) {
  return props.state.nodes.find((node) => node.id === id)?.name ?? '—'
}

function date(timestamp: string) {
  const value = new Date(timestamp)
  return Number.isNaN(value.valueOf()) ? timestamp : value.toLocaleString(locale.value)
}

function changeMode(event: Event) {
  const input = event.currentTarget as HTMLInputElement
  const enabled = input.checked
  input.checked = props.state.autoFallback
  emit('change', { action: 'mode', enabled })
}
</script>
