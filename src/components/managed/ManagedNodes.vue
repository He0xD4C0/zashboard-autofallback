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
    <ul v-else class="node-grid grid gap-2">
      <li v-for="node in visibleNodes" :key="node.id" class="min-w-0">
        <article
          class="node-card relative rounded-md border"
          :class="node.id === selectedId
            ? 'proxy-active-card border-primary bg-primary text-primary-content'
            : 'border-base-300 bg-base-100 text-base-content'"
        >
          <button
            type="button"
            class="node-select flex size-full flex-col gap-0.5 rounded-[inherit] px-2 py-1.5 text-start"
            :title="node.name"
            :aria-labelledby="headingId + '-' + node.id"
            :aria-describedby="headingId + '-status-' + node.id"
            :aria-pressed="node.id === selectedId"
            :aria-disabled="selectionUnavailable(node) || undefined"
            @click="select(node)"
          >
            <span class="flex w-full items-start gap-1">
              <span
                :id="headingId + '-' + node.id"
                class="line-clamp-2 min-w-0 text-sm leading-4 font-semibold wrap-anywhere"
              >
                {{ node.name }}
              </span>
              <CheckCircleIcon
                v-if="node.id === state.activeId"
                class="size-3.5 shrink-0"
                :title="t('managedActiveNode')"
                aria-hidden="true"
              />
              <StarIcon
                v-if="node.id === state.preferredId"
                class="size-3.5 shrink-0"
                :title="t('managedPreferredNode')"
                aria-hidden="true"
              />
            </span>
            <span :id="headingId + '-status-' + node.id" class="flex min-h-0 grow flex-col gap-0.5">
              <span class="my-auto flex flex-wrap items-baseline gap-x-1.5 text-xs leading-3.5">
                <span class="inline-flex items-center gap-1">
                  <span class="size-1.5 shrink-0 rounded-full" :class="statusDots[node.health]" aria-hidden="true" />
                  {{ t(statusLabels[node.health]) }}
                </span>
                <span v-if="node.id === state.activeId" class="sr-only">{{ t('managedActiveNode') }}</span>
                <span v-if="node.id === state.preferredId" class="sr-only">{{ t('managedPreferredNode') }}</span>
                <span v-if="node.latencyMs !== null" class="whitespace-nowrap">
                  <span class="sr-only">{{ t('latency') }} </span>{{ node.latencyMs }} ms
                </span>
                <span v-if="node.score !== null" class="whitespace-nowrap">{{ t('managedNodeScore', { score: node.score }) }}</span>
              </span>
              <time
                v-if="node.lastChecked"
                class="node-checked"
                :datetime="node.lastChecked"
                :title="formatChecked(node.lastChecked, fullDate)"
              >
                <span aria-hidden="true">{{ formatChecked(node.lastChecked, shortDate) }}</span>
                <span class="sr-only">{{ formatChecked(node.lastChecked, fullDate) }}</span>
              </time>
            </span>
          </button>
          <button
            type="button"
            class="node-test bg-base-200 text-base-content inline-flex items-center justify-center gap-0.5 rounded-full px-1.5 text-xs font-medium enabled:cursor-pointer enabled:hover:shadow-sm"
            :aria-label="t('managedTestNode') + ' ' + node.name"
            :aria-busy="testingId === node.id || undefined"
            :title="t('managedTestNode') + ' ' + node.name"
            :disabled="disabled"
            @click="emit('change', { action: 'probe', id: node.id })"
          >
            <span v-if="testingId === node.id" class="loading loading-dots size-3" aria-hidden="true" />
            <BoltIcon v-else class="size-3" aria-hidden="true" />
            {{ t('managedTestNodeShort') }}
          </button>
        </article>
      </li>
    </ul>
  </section>
</template>

<script setup lang="ts">
import { copySorted } from '@/helper/array'
import type { ManagedNode, ManagedNodeChange, ManagedNodesState } from '@/types/managed-panel'
import { BoltIcon, CheckCircleIcon, StarIcon } from '@heroicons/vue/24/outline'
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'

const props = defineProps<{
  state: ManagedNodesState
  disabled: boolean
  testingId?: string
  disconnectOnSelect?: boolean
}>()
const emit = defineEmits<{ change: [request: ManagedNodeChange] }>()
const { t, locale } = useI18n()
const headingId = 'managed-proxy-nodes-title'
const query = ref('')
const selectedId = computed(() =>
  (props.state.autoFallback ? null : props.state.preferredId) ?? props.state.activeId,
)
const rankedNodes = computed(() =>
  copySorted(props.state.nodes, (first, second) => {
    if (first.score === second.score) return 0
    if (first.score === null) return 1
    if (second.score === null) return -1
    return second.score - first.score
  }),
)
const visibleNodes = computed(() => {
  const filter = query.value.toLocaleLowerCase()
  const nodes = rankedNodes.value
  return filter ? nodes.filter((node) => node.name.toLocaleLowerCase().includes(filter)) : nodes
})
const statusLabels = {
  unknown: 'diagnosticMissing',
  healthy: 'diagnosticHealthy',
  degraded: 'diagnosticDegraded',
  unhealthy: 'managedNodeUnhealthy',
}

const statusDots = {
  healthy: 'bg-success',
  degraded: 'bg-warning',
  unhealthy: 'bg-error',
  unknown: 'bg-current opacity-50',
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

const shortDate = computed(() => new Intl.DateTimeFormat(locale.value, {
  month: 'numeric',
  day: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
  second: '2-digit',
  hourCycle: 'h23',
}))
const fullDate = computed(() => new Intl.DateTimeFormat(locale.value, { dateStyle: 'medium', timeStyle: 'medium' }))

function formatChecked(timestamp: string, format: Intl.DateTimeFormat) {
  const value = new Date(timestamp)
  return Number.isNaN(value.valueOf()) ? timestamp : format.format(value)
}
</script>

<style scoped>
.node-grid {
  grid-template-columns: repeat(auto-fill, min(100%, 11rem));
}

.node-card {
  block-size: 6rem;
}

.node-checked {
  margin-inline-end: 2.75rem;
  font-size: 0.75rem;
  line-height: 1.5rem;
  opacity: 0.8;
}

.node-test {
  position: absolute;
  inset-block-end: 0.25rem;
  inset-inline-end: 0.25rem;
  min-inline-size: 2.75rem;
  min-block-size: 1.5rem;
}

@media (pointer: coarse) {
  .node-test::after {
    position: absolute;
    inset-inline: 0;
    inset-block-end: -0.25rem;
    block-size: 2.75rem;
    content: '';
  }
}

.node-select:not([aria-disabled='true']) {
  cursor: pointer;
}

.node-select:focus-visible {
  outline: 2px solid currentColor;
  outline-offset: 2px;
}

@media (hover: hover) {
  .node-select:not([aria-disabled='true']):hover {
    box-shadow: inset 0 0 0 1px var(--color-base-content);
  }
}

.node-select:not([aria-disabled='true']):active {
  box-shadow: inset 0 0 0 2px var(--color-base-content);
}
</style>
