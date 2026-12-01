<template>
  <main class="mx-auto w-full max-w-5xl space-y-3 px-4 pt-4 pb-24 sm:px-6 lg:pb-6">
    <h1 v-if="!nodes" class="text-2xl font-semibold">{{ t('managedChooseProxyNode') }}</h1>
    <div v-if="readError" class="alert alert-error flex flex-wrap" role="alert">
      <span>{{ readError }}</span>
      <button type="button" class="btn btn-sm" :disabled="waiting" @click="refresh">{{ t('retry') }}</button>
    </div>
    <p v-if="actionError" class="alert alert-error" role="alert">{{ actionError }}</p>
    <p v-if="core && core.status !== 'running'" class="text-sm" role="status">
      {{ t('managedCoreStatus') }} · {{ t('managedCoreStatus_' + core.status) }}
    </p>
    <p v-if="submitting || job || core?.busy || (!nodes && !readError)" class="text-sm" role="status">
      {{ t('managedCoreWorking') }}
    </p>
    <ManagedNodes v-if="nodes" :state="nodes" :disabled="disabled" primary @change="changeNode" />
  </main>
</template>

<script setup lang="ts">
import ManagedNodes from '@/components/managed/ManagedNodes.vue'
import { managedCoreUrl, managedNodesUrl } from '@/helper/managed-core'
import { activeBackend } from '@/store/setup'
import type { ManagedNodeChange, ManagedNodesState } from '@/types/managed-panel'
import { useIntervalFn } from '@vueuse/core'
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'

type CoreState = {
  status: 'running' | 'stopped' | 'starting' | 'stopping' | 'failed'
  busy: boolean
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
const readError = ref('')
const actionError = ref('')
const disabled = computed(() =>
  submitting.value || !!job.value || !!readError.value ||
  core.value?.status !== 'running' || core.value.busy,
)
let pending: AbortController | undefined
let disposed = false
let nextRefreshAt = 0
let readSequence = 0

async function request<T>(url: URL, body?: ManagedNodeChange & { revision: number }) {
  const controller = new AbortController()
  pending = controller
  const timer = window.setTimeout(() => controller.abort(), 8000)
  try {
    const response = await fetch(url, {
      method: body ? 'POST' : 'GET',
      headers: {
        Authorization: 'Bearer ' + (activeBackend.value?.password ?? ''),
        ...(body ? { 'Content-Type': 'application/json' } : {}),
      },
      body: body ? JSON.stringify(body) : undefined,
      cache: 'no-store',
      redirect: 'error',
      signal: controller.signal,
    })
    const data = await response.json().catch(() => null)
    if (!response.ok || !data) {
      const message = response.status === 401 ? t('unauthorizedTip') : data?.error || t('managedCoreUnavailable')
      throw new PanelError(response.status, message)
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
    if (!job.value || finished) {
      const state = await request<ManagedNodesState>(managedNodesUrl)
      if (!Array.isArray(state.nodes) || !Number.isInteger(state.revision)) throw new Error()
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

async function changeNode(change: ManagedNodeChange) {
  if (disabled.value || !nodes.value) return
  submitting.value = true
  if (waiting.value) {
    ++readSequence
    pending?.abort()
    waiting.value = false
  }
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
  if (job.value || Date.now() >= nextRefreshAt) void refresh()
}, 1500)
onBeforeUnmount(() => {
  disposed = true
  pending?.abort()
})
</script>
