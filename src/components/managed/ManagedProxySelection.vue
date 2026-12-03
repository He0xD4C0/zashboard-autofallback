<template>
  <main class="w-full min-w-0 space-y-3 px-3 pt-4 pb-24 sm:px-6 lg:pb-6">
    <h1 v-if="!nodes" class="text-2xl font-semibold">{{ t('managedChooseProxyNode') }}</h1>
    <div v-if="readError" class="alert alert-error flex flex-wrap" role="alert">
      <span>{{ readError }}</span>
      <button type="button" class="btn btn-sm" :disabled="waiting" @click="refresh">{{ t('retry') }}</button>
    </div>
    <p v-if="actionError && !settingsAction" class="alert alert-error" role="alert">{{ actionError }}</p>
    <p v-if="core && core.status !== 'running'" class="text-sm" role="status">
      {{ t('managedCoreStatus') }} · {{ t('managedCoreStatus_' + core.status) }}
    </p>
    <p v-if="!activeProbe && (submitting || job || core?.busy || (!nodes && !readError))" class="text-sm" role="status">
      {{ t('managedCoreWorking') }}
    </p>
    <ManagedNodes
      v-if="nodes"
      :state="nodes"
      :disabled="disabled"
      :running="core?.status === 'running'"
      :testing-id="activeProbe?.scope === 'node' ? activeProbe.id : undefined"
      :disconnect-on-select="disconnect"
      @change="changeNode"
    />
    <PageSettings :route-name="ROUTE_NAME.proxies">
      <div v-if="nodes" class="space-y-4">
        <div class="space-y-2">
          <label class="flex min-h-11 cursor-pointer items-center justify-between gap-3 font-medium">
            <span>{{ t('managedAutoFallback') }}</span>
            <input
              type="checkbox"
              switch
              role="switch"
              class="toggle shrink-0"
              :checked="nodes.autoFallback"
              :disabled="modeDisabled"
              :aria-describedby="modeDescriptionId"
              @change="changeMode"
            />
          </label>
          <p :id="modeDescriptionId" class="text-sm opacity-80">
            {{ t(nodes.autoFallback ? 'managedAutoImproveOn' : 'managedAutoImproveOff') }}
            {{ t('managedHardFailover') }}
          </p>
        </div>
        <form class="space-y-2" @submit.prevent="saveInterval">
          <label :for="intervalId" class="block text-sm font-medium">
            {{ t('managedFallbackInterval') }}
          </label>
          <div class="flex flex-wrap items-center gap-2">
            <input
              :id="intervalId"
              v-model.number="interval"
              type="number"
              class="input min-h-11 min-w-0 flex-1"
              required
              :min="MIN_FALLBACK_INTERVAL"
              :max="MAX_FALLBACK_INTERVAL"
              :disabled="policyDisabled"
              :aria-describedby="intervalHintId"
            />
            <button type="submit" class="btn min-h-11" :disabled="policyDisabled || interval === savedInterval">
              {{ t('save') }}
            </button>
          </div>
          <p :id="intervalHintId" class="text-sm opacity-80">
            {{ t('managedFallbackIntervalHint', { min: MIN_FALLBACK_INTERVAL, max: MAX_FALLBACK_INTERVAL }) }}
          </p>
        </form>
        <label v-if="!nodes.autoFallback" class="flex min-h-11 cursor-pointer items-center gap-3 text-sm">
          <input v-model="disconnect" type="checkbox" class="checkbox checkbox-sm shrink-0" :disabled="disabled" />
          {{ t('managedDisconnectAfterSwitch') }}
        </label>
        <button
          type="button"
          class="btn min-h-11 w-full"
          :disabled="disabled || !nodes.nodes.length"
          :aria-busy="(activeProbe?.scope === 'pool' && !activeProbe.scheduled) || undefined"
          @click="changeNode({ action: 'probe' }, true)"
        >
          {{ t('managedTestAllNodes') }}
        </button>
        <p v-if="activeProbe?.scope === 'pool'" role="status" class="text-sm">
          {{ t(activeProbe.scheduled ? 'managedScheduledProbeRunning' : 'managedAllNodesTesting') }}
        </p>
        <p v-else-if="settingsAction && (submitting || job)" role="status" class="text-sm">
          {{ t('managedCoreWorking') }}
        </p>
        <p v-if="settingsAction && actionError" class="alert alert-error" role="alert">{{ actionError }}</p>
      </div>
      <p v-else role="status" class="text-sm">{{ readError || t('managedCoreWorking') }}</p>
    </PageSettings>
  </main>
</template>

<script setup lang="ts">
import ManagedNodes from '@/components/managed/ManagedNodes.vue'
import PageSettings from '@/components/sidebar/PageSettings.vue'
import { ROUTE_NAME } from '@/constant'
import { reauthenticateLocalBackend } from '@/helper/local-sign-in'
import { managedCoreUrl, managedNodesUrl } from '@/helper/managed-core'
import { activeBackend } from '@/store/setup'
import type { ManagedNodeChange, ManagedNodesState } from '@/types/managed-panel'
import { useIntervalFn } from '@vueuse/core'
import { computed, onBeforeUnmount, onMounted, ref, useId, watch } from 'vue'
import { useI18n } from 'vue-i18n'

const MIN_FALLBACK_INTERVAL = 30
const MAX_FALLBACK_INTERVAL = 3600
const DEFAULT_FALLBACK_INTERVAL = 300

type ProbeStatus = { scope: 'node'; id: string } | { scope: 'pool'; scheduled: boolean }

type CoreState = {
  status: 'running' | 'stopped' | 'starting' | 'stopping' | 'failed'
  busy: boolean
  nodeSelectionBusy?: boolean
  activeProbe?: ProbeStatus
  job?: { status: 'running' | 'ok' | 'failed'; message: string }
}

class PanelError extends Error {
  constructor(readonly status: number, message: string) {
    super(message)
  }
}

const { t } = useI18n()
const nodes = ref<ManagedNodesState>()
const core = ref<CoreState>()
const job = ref('')
const waiting = ref(false)
const submitting = ref(false)
const requestedProbe = ref<Extract<ManagedNodeChange, { action: 'probe' }>>()
const activeProbe = computed<ProbeStatus | undefined>(() => {
  if ((!submitting.value && !job.value) || !requestedProbe.value) return core.value?.activeProbe
  const { id } = requestedProbe.value
  return id === undefined ? { scope: 'pool', scheduled: false } : { scope: 'node', id }
})
const readError = ref('')
const actionError = ref('')
const settingsAction = ref(false)
const disconnect = ref(false)
const modeDescriptionId = useId()
const intervalId = useId()
const intervalHintId = useId()
const savedInterval = computed(() => nodes.value?.fallbackIntervalSeconds ?? DEFAULT_FALLBACK_INTERVAL)
const interval = ref<number | string>(savedInterval.value)
watch(savedInterval, (value, previous) => {
  if (interval.value === previous) interval.value = value
})
const policyDisabled = computed(() =>
  submitting.value || !!job.value || !!readError.value ||
  core.value?.status !== 'running',
)
const modeDisabled = computed(() => policyDisabled.value || (core.value?.nodeSelectionBusy ?? core.value?.busy))
const disabled = computed(() => policyDisabled.value || !!core.value?.busy)
let pending: AbortController | undefined
let disposed = false
let nextRefreshAt = 0
let readSequence = 0

async function request<T>(url: URL, body?: ManagedNodeChange & { revision: number }) {
  const backend = activeBackend.value
  if (!backend) throw new PanelError(401, t('unauthorizedTip'))
  const controller = new AbortController()
  pending = controller
  const timer = window.setTimeout(() => controller.abort(), 8000)
  try {
    const response = await fetch(url, {
      method: body ? 'POST' : 'GET',
      headers: {
        Authorization: `Bearer ${backend.password}`,
        ...(body ? { 'Content-Type': 'application/json' } : {}),
      },
      body: body ? JSON.stringify(body) : undefined,
      cache: 'no-store',
      redirect: 'error',
      signal: controller.signal,
    })
    if (response.status === 401) {
      await reauthenticateLocalBackend(backend)
      throw new PanelError(401, t('unauthorizedTip'))
    }
    const data = await response.json().catch(() => null)
    if (!response.ok || !data) {
      throw new PanelError(response.status, data?.error || t('managedCoreUnavailable'))
    }
    return data as T
  } finally {
    window.clearTimeout(timer)
    if (pending === controller) pending = undefined
  }
}

const errorMessage = (cause: unknown) => cause instanceof PanelError ? cause.message : t('managedCoreUnavailable')

async function refresh() {
  if (disposed || waiting.value || submitting.value) return
  const sequence = ++readSequence
  const stale = () => disposed || sequence !== readSequence
  waiting.value = true
  const url = new URL(managedCoreUrl)
  if (job.value) url.searchParams.set('job', job.value)
  try {
    const status = await request<CoreState>(url)
    if (stale()) return
    core.value = status
    const finished = status.job && status.job.status !== 'running'
    if (!job.value || status.nodeSelectionBusy || finished) {
      const state = await request<ManagedNodesState>(managedNodesUrl)
      if (!Array.isArray(state.nodes) || !Number.isInteger(state.revision) ||
        state.nodes.some((node) => typeof node?.id !== 'string' || !node.id)) {
        throw new Error('Invalid managed node list')
      }
      if (stale()) return
      nodes.value = state
    }
    if (finished) {
      job.value = ''
      if (status.job?.status === 'failed') actionError.value = status.job.message || t('managedCoreUnavailable')
    }
    readError.value = ''
  } catch (cause) {
    if (stale()) return
    if (cause instanceof PanelError && cause.status === 401) {
      nodes.value = undefined
      core.value = undefined
      job.value = ''
    } else if (job.value && cause instanceof PanelError && cause.status === 404) {
      job.value = ''
    }
    readError.value = errorMessage(cause)
  } finally {
    if (!stale()) {
      nextRefreshAt = Date.now() + 10000
      waiting.value = false
    }
  }
}

function changeMode(event: Event) {
  const input = event.currentTarget as HTMLInputElement
  const enabled = input.checked
  input.checked = nodes.value?.autoFallback ?? false
  void changeNode({ action: 'mode', enabled }, true)
}

function saveInterval() {
  const seconds = interval.value
  if (typeof seconds === 'number' && Number.isInteger(seconds) &&
    seconds >= MIN_FALLBACK_INTERVAL && seconds <= MAX_FALLBACK_INTERVAL && seconds !== savedInterval.value) {
    void changeNode({ action: 'interval', seconds }, true)
  }
}

async function changeNode(change: ManagedNodeChange, inSettings = false) {
  const blocked = change.action === 'mode' ? modeDisabled.value :
    change.action === 'interval' ? policyDisabled.value : disabled.value
  if (blocked || !nodes.value) return
  requestedProbe.value = change.action === 'probe' ? change : undefined
  submitting.value = true
  if (waiting.value) {
    ++readSequence
    pending?.abort()
    waiting.value = false
  }
  settingsAction.value = inSettings
  actionError.value = ''
  try {
    const result = await request<{ job: string | null }>(managedNodesUrl, {
      ...change,
      revision: nodes.value.revision,
    })
    if (!disposed) job.value = result.job || ''
  } catch (cause) {
    if (!disposed) actionError.value = errorMessage(cause)
  } finally {
    submitting.value = false
    void refresh()
  }
}

onMounted(refresh)
useIntervalFn(() => {
  if (job.value || core.value?.nodeSelectionBusy || core.value?.activeProbe || Date.now() >= nextRefreshAt) void refresh()
}, 1500)
onBeforeUnmount(() => {
  disposed = true
  pending?.abort()
})
</script>
