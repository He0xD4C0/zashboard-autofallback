<template>
  <section class="space-y-3" aria-labelledby="managed-nodes-title">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <h2 id="managed-nodes-title" class="font-semibold">{{ t('managedNodes') }}</h2>
      <button type="button" class="btn btn-sm" :disabled="disabled || !state.nodes.length"
        @click="emit('change', { action: 'probe' })">{{ t('managedSubscriptionTestNodes') }}</button>
    </div>
    <dl class="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
      <dt>{{ t('managedActiveNode') }}</dt>
      <dd class="break-words">{{ nodeName(state.activeId) }}</dd>
      <dt>{{ t('managedPreferredNode') }}</dt>
      <dd class="break-words">{{ nodeName(state.preferredId) }}</dd>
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
    <p v-if="state.autoFallback" class="text-sm opacity-70">{{ t('managedProxySelectionLocked') }}</p>
    <p v-if="!state.nodes.length" class="text-sm opacity-70">{{ t('noData') }}</p>
    <ul v-else class="divide-y divide-base-300">
      <li v-for="node in state.nodes" :key="node.id" class="flex flex-wrap items-center justify-between gap-2 py-2">
        <div class="min-w-0">
          <p class="break-words text-sm font-medium">{{ node.name }}</p>
          <p class="text-xs opacity-70">
            <span :class="statusClass(node.health)">{{ t(statusLabels[node.health]) }}</span>
            <span v-if="node.id === state.activeId"> · {{ t('managedActiveNode') }}</span>
            <span v-if="node.id === state.preferredId"> · {{ t('managedPreferredNode') }}</span>
            <span v-if="!node.eligible"> · {{ t('managedNodeIneligible') }}</span>
          </p>
          <p v-if="node.latencyMs !== null || node.score !== null || node.lastChecked" class="text-xs opacity-70">
            <span v-if="node.latencyMs !== null" class="mr-2">{{ t('latency') }} {{ node.latencyMs }} ms</span>
            <span v-if="node.score !== null" class="mr-2">{{ t('managedNodeScore', { score: node.score }) }}</span>
            <time v-if="node.lastChecked" :datetime="node.lastChecked">{{ date(node.lastChecked) }}</time>
          </p>
        </div>
        <div class="flex flex-wrap gap-1">
          <button type="button" class="btn btn-xs" :disabled="disabled"
            @click="emit('change', { action: 'probe', id: node.id })">{{ t('managedTestNode') }}</button>
          <button type="button" class="btn btn-xs"
            :disabled="disabled || state.autoFallback || !node.eligible || state.preferredId === node.id"
            @click="emit('change', { action: 'select', id: node.id, disconnect })">{{ t('managedSelectNode') }}</button>
        </div>
      </li>
    </ul>
  </section>
</template>

<script setup lang="ts">
import type { ManagedNode, ManagedNodeChange, ManagedNodesState } from '@/types/managed-panel'
import { ref } from 'vue'
import { useI18n } from 'vue-i18n'

const props = defineProps<{ state: ManagedNodesState; disabled: boolean }>()
const emit = defineEmits<{ change: [request: ManagedNodeChange] }>()
const { t, locale } = useI18n()
const disconnect = ref(false)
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
