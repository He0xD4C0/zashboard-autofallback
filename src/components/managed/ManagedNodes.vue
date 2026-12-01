<template>
  <section class="space-y-3" :aria-labelledby="headingId">
    <h1 :id="headingId" class="text-2xl font-semibold">{{ t('managedChooseProxyNode') }}</h1>
    <dl class="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
      <dt>{{ t('managedActiveNode') }}</dt>
      <dd class="wrap-anywhere">{{ nodeName(state.activeId) }}</dd>
      <dt>{{ t('managedPreferredNode') }}</dt>
      <dd class="wrap-anywhere">{{ nodeName(state.preferredId) }}</dd>
    </dl>
    <p v-if="state.autoFallback" class="text-sm opacity-80">
      {{ t('managedProxySelectionLocked') }}
    </p>
    <label v-if="state.nodes.length" class="block max-w-sm">
      <span class="mb-1 block text-sm">{{ t('search') }}</span>
      <input v-model.trim="query" type="search" class="input input-bordered w-full" />
    </label>
    <p v-if="!visibleNodes.length" class="text-sm opacity-70">{{ t('noData') }}</p>
    <ul v-else class="node-grid grid gap-3">
      <li v-for="node in visibleNodes" :key="node.id" class="min-w-0">
        <article class="node-card relative grid h-full grid-rows-[1fr_auto] rounded-box border">
          <button
            type="button"
            class="node-select rounded-box px-3 pt-3 pb-2 text-start"
            :aria-labelledby="headingId + '-' + node.id"
            :aria-describedby="headingId + '-status-' + node.id"
            :aria-pressed="node.id === selectedId"
            :aria-disabled="selectionUnavailable(node) || undefined"
            @click="select(node)"
          >
            <span class="flex items-start justify-between gap-2">
              <span :id="headingId + '-' + node.id" class="min-w-0 text-sm font-semibold wrap-anywhere">
                {{ node.name }}
              </span>
              <CheckCircleIcon v-if="node.id === selectedId" class="size-5 shrink-0" aria-hidden="true" />
            </span>
            <span :id="headingId + '-status-' + node.id" class="mt-2 block text-xs">
              <span :class="statusClass(node.health)">{{ t(statusLabels[node.health]) }}</span>
              <span v-if="node.id === state.activeId"> · {{ t('managedActiveNode') }}</span>
              <span v-if="node.id === state.preferredId"> · {{ t('managedPreferredNode') }}</span>
              <span
                v-if="node.latencyMs !== null || node.score !== null || node.lastChecked"
                class="mt-1 flex flex-wrap gap-x-2 gap-y-1 opacity-80"
              >
                <span v-if="node.latencyMs !== null">{{ t('latency') }} {{ node.latencyMs }} ms</span>
                <span v-if="node.score !== null">{{ t('managedNodeScore', { score: node.score }) }}</span>
                <time v-if="node.lastChecked" :datetime="node.lastChecked">{{ date(node.lastChecked) }}</time>
              </span>
            </span>
          </button>
          <footer class="flex justify-end px-2 pb-2">
            <button
              type="button"
              class="btn btn-ghost btn-sm relative z-1 min-h-11"
              :disabled="disabled"
              @click="emit('change', { action: 'probe', id: node.id })"
            >
              {{ t('managedTestNode') }}<span class="sr-only"> {{ node.name }}</span>
            </button>
          </footer>
        </article>
      </li>
    </ul>
  </section>
</template>

<script setup lang="ts">
import type { ManagedNode, ManagedNodeChange, ManagedNodesState } from '@/types/managed-panel'
import { CheckCircleIcon } from '@heroicons/vue/24/outline'
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'

const props = defineProps<{
  state: ManagedNodesState
  disabled: boolean
  disconnectOnSelect?: boolean
}>()
const emit = defineEmits<{ change: [request: ManagedNodeChange] }>()
const { t, locale } = useI18n()
const headingId = 'managed-proxy-nodes-title'
const query = ref('')
const selectedId = computed(() =>
  (props.state.autoFallback ? null : props.state.preferredId) ?? props.state.activeId,
)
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

function selectionUnavailable(node: ManagedNode) {
  return props.disabled || props.state.autoFallback ||
    (props.state.preferredId === node.id && props.state.activeId === node.id)
}

function select(node: ManagedNode) {
  if (!selectionUnavailable(node)) {
    emit('change', { action: 'select', id: node.id, disconnect: props.disconnectOnSelect ?? false })
  }
}

function nodeName(id: string | null) {
  return props.state.nodes.find((node) => node.id === id)?.name ?? '—'
}

function date(timestamp: string) {
  const value = new Date(timestamp)
  return Number.isNaN(value.valueOf()) ? timestamp : value.toLocaleString(locale.value)
}

</script>

<style scoped>
.node-grid {
  grid-template-columns: repeat(auto-fill, minmax(min(100%, 14rem), 1fr));
}

.node-card {
  background: var(--color-base-100);
  border-color: var(--color-base-300);
}

.node-card:has(.node-select[aria-pressed='true']) {
  border-color: var(--color-primary);
  background: color-mix(in oklab, var(--color-base-100) 92%, var(--color-primary));
}

.node-select::after {
  position: absolute;
  inset: 0;
  border-radius: inherit;
  content: '';
}

.node-select:not([aria-disabled='true']) {
  cursor: pointer;
}

.node-select:focus-visible {
  outline: none;
}

.node-select:focus-visible::after {
  outline: 2px solid currentColor;
  outline-offset: 2px;
}

@media (hover: hover) {
  .node-select:not([aria-disabled='true']):hover::after {
    box-shadow: inset 0 0 0 1px var(--color-base-content);
  }
}

.node-select:not([aria-disabled='true']):active::after {
  box-shadow: inset 0 0 0 2px var(--color-base-content);
}
</style>
