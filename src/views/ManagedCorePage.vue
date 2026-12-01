<template>
  <main class="mx-auto w-full max-w-4xl min-w-0 p-5 pb-24 md:pb-5">
    <RouterLink
      :to="{ name: activeBackend ? ROUTE_NAME.settings : ROUTE_NAME.setup }"
      class="btn btn-ghost btn-sm mb-3"
    >{{ t('back') }}</RouterLink>
    <h1 class="text-xl font-semibold">{{ t('managedCore') }}</h1>

    <form v-if="!state" class="mt-4 flex flex-wrap items-end gap-2" @submit.prevent="refresh">
      <label class="form-control">
        <span class="mb-1 text-sm">{{ t('password') }}</span>
        <input
          v-model="credential"
          type="password"
          autocomplete="current-password"
          class="input input-bordered"
          required
        />
      </label>
      <button class="btn btn-primary" :disabled="waiting">{{ t('submit') }}</button>
    </form>

    <template v-if="state">
      <dl class="mt-4 grid grid-cols-[auto_1fr] gap-x-5 gap-y-1 text-sm">
        <dt>{{ t('managedCoreStatus') }}</dt>
        <dd>{{ t('managedCoreStatus_' + state.status) }}</dd>
        <dt>{{ t('managedCoreVersion') }}</dt>
        <dd>{{ state.current || '—' }}</dd>
        <dt>{{ t('managedCorePrevious') }}</dt>
        <dd>{{ state.previous || '—' }}</dd>
      </dl>
      <div class="my-4 flex flex-wrap gap-2" :aria-busy="!!job">
        <button class="btn btn-sm" :disabled="busy || state.status === 'running'"
          @click="run('start')">{{ t('managedCoreStart') }}</button>
        <button class="btn btn-sm" :disabled="busy || state.status !== 'running'"
          @click="run('stop')">{{ t('managedCoreStop') }}</button>
        <button class="btn btn-sm" :disabled="busy || state.status !== 'running'"
          @click="run('restart')">{{ t('restartCore') }}</button>
        <button class="btn btn-sm" :disabled="busy || !state.previous"
          @click="run('rollback')">{{ t('managedCoreRollback') }}</button>
      </div>
      <form class="flex flex-wrap items-end gap-2" @submit.prevent="run('upgrade')">
        <label class="form-control">
          <span class="mb-1 text-sm">{{ t('managedCoreRelease') }}</span>
          <input v-model.trim="version" class="input input-bordered" placeholder="v1.19.33"
            pattern="v[0-9]+\.[0-9]+\.[0-9]+" required />
        </label>
        <button class="btn btn-primary" :disabled="busy">{{ t('upgradeCore') }}</button>
      </form>

      <div v-if="pending || activeRevision !== undefined" class="mt-6 flex flex-wrap items-center justify-between gap-2">
        <div class="text-sm">
          <p v-if="activeRevision !== undefined">{{ t('managedActiveRevision', { revision: activeRevision }) }}</p>
          <p v-if="pending && draftRevision !== undefined">{{ t('managedDraftRevision', { revision: draftRevision }) }}</p>
          <p v-if="pending" role="status">{{ t('managedSubscriptionPending') }}</p>
        </div>
        <button type="button" class="btn btn-primary btn-sm"
          :disabled="busy || state.status !== 'running' || draftRevision === undefined" @click="applyDraft">
          {{ t(pending ? 'apply' : 'refresh') }}
        </button>
      </div>
      <p v-if="loadError" class="mt-3 text-sm text-error" role="status">{{ t('managedDraftLoadError') }}</p>

      <div class="mt-6 space-y-6">
        <ManagedSourceGroups v-if="subscriptions" kind="subscriptions" :groups="subscriptions.groups"
          :disabled="busy || !readable.subscriptions" :preview-busy="previewWorking" :mutate="changeSubscriptions"
          @preview="previewSubscription" />
        <div
          v-if="rules"
          :id="managedRulesSectionId"
          class="space-y-6"
          tabindex="-1"
        >
          <p v-if="rules.source" class="break-all text-sm">
            {{ t('managedRulesCurrent') }} {{ rules.source }}
            <code v-if="rules.officialRevision" :title="rules.officialRevision">{{ rules.officialRevision.slice(0, 12) }}</code>
          </p>
          <ManagedSourceGroups
            kind="rules"
            :groups="rules.groups"
            :disabled="busy || !readable.rules"
            :mutate="changeRules"
          />
          <ManagedLocalRules
            :rules="rules.localRules"
            :unapplied-rules="rules.unappliedLocalRules ?? []"
            :disabled="busy || !readable.rules"
            :mutate="saveLocalRules"
          />
        </div>
        <ManagedNodes
          v-if="nodes"
          :id="managedNodesSectionId"
          tabindex="-1"
          :state="nodes"
          :disabled="busy || !readable.nodes || state.status !== 'running'"
          @change="changeNode"
        />
      </div>

      <DialogWrapper
        v-model="previewOpen"
        :title="t('managedSubscriptionPreviewTitle', { name: previewTarget?.name || '' })"
        box-class="max-w-2xl"
      >
        <div class="space-y-3" :aria-busy="previewWorking">
          <p v-if="previewWorking" role="status">{{ t('managedSubscriptionTesting') }}</p>
          <p v-else-if="previewError" class="alert alert-error" role="alert">{{ previewError }}</p>
          <template v-else-if="previewResult">
            <p v-if="previewResult.source === 'cache'" class="text-sm opacity-70">
              {{ t('managedSubscriptionPreviewCached') }}
            </p>
            <template v-if="previewResult.nodes.length">
              <p role="status">{{ t('managedSubscriptionReachableCount', {
                reachable: previewResult.nodes.filter(node => node.delayMs !== null).length,
                total: previewResult.nodes.length,
              }) }}</p>
              <table class="table table-sm w-full table-fixed">
                <thead>
                  <tr>
                    <th class="w-1/2" scope="col">{{ t('name') }}</th>
                    <th scope="col">{{ t('type') }}</th>
                    <th scope="col">{{ t('latency') }}</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="(node, index) in previewResult.nodes" :key="index">
                    <th class="break-words font-medium" scope="row">{{ node.name }}</th>
                    <td class="break-words">{{ node.type || '—' }}</td>
                    <td class="break-words" :class="node.delayMs === null ? 'text-error' : 'text-success'">
                      {{ node.delayMs === null ? t('managedSubscriptionUnreachable') : node.delayMs + ' ms' }}
                    </td>
                  </tr>
                </tbody>
              </table>
            </template>
            <p v-else role="status">{{ t('managedSubscriptionNoNodes') }}</p>
          </template>
          <button v-if="previewTarget && !previewWorking" type="button" class="btn btn-sm"
            @click="previewSubscription(previewTarget)">
            {{ t('managedSubscriptionRetest') }}
          </button>
        </div>
      </DialogWrapper>
    </template>

    <p v-if="job" class="mt-4 text-sm" role="status">{{ t('managedCoreWorking') }}</p>
    <p v-if="error || state?.message" class="alert alert-error mt-4" role="alert">
      {{ error || state?.message }}
    </p>
  </main>
</template>

<script setup lang="ts">
import DialogWrapper from '@/components/common/DialogWrapper.vue'
import ManagedLocalRules from '@/components/managed/ManagedLocalRules.vue'
import ManagedNodes from '@/components/managed/ManagedNodes.vue'
import ManagedSourceGroups from '@/components/managed/ManagedSourceGroups.vue'
import { ROUTE_NAME } from '@/constant'
import {
  isManagedBackend,
  managedCoreUrl,
  managedNodesRoute,
  managedNodesSectionId,
  managedNodesUrl,
  managedRulesRoute,
  managedRulesSectionId,
} from '@/helper/managed-core'
import { activeBackend, backendList } from '@/store/setup'
import type {
  ManagedNodeChange,
  ManagedNodesState,
  ManagedPreview,
  ManagedRevision,
  ManagedRulesState,
  ManagedSourceChange,
  ManagedSourceState,
} from '@/types/managed-panel'
import { useIntervalFn } from '@vueuse/core'
import { computed, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute } from 'vue-router'

type Lifecycle = 'start' | 'stop' | 'restart' | 'rollback' | 'upgrade'
type CoreState = {
  status: 'running' | 'stopped' | 'starting' | 'stopping' | 'failed'
  current: string | null
  previous: string | null
  message: string
  busy: boolean
  pending?: boolean
  job?: { status: string; message: string }
}
type SubscriptionPreview = {
  name: string
  source: 'fresh' | 'cache'
  nodes: { name: string; type: string; delayMs: number | null }[]
}

const { t } = useI18n()
const credential = ref(backendList.value.find(isManagedBackend)?.password || '')
const state = ref<CoreState>()
const version = ref('')
const subscriptions = ref<ManagedSourceState>()
const rules = ref<ManagedRulesState>()
const nodes = ref<ManagedNodesState>()
const route = useRoute()
watch(
  [() => route.hash, () => Boolean(nodes.value), () => Boolean(rules.value)],
  ([hash, nodesLoaded, rulesLoaded]) => {
    const targetId =
      hash === managedNodesRoute.hash && nodesLoaded
        ? managedNodesSectionId
        : hash === managedRulesRoute.hash && rulesLoaded
          ? managedRulesSectionId
          : undefined
    const target = targetId && document.getElementById(targetId)
    if (target) {
      target.focus({ preventScroll: true })
      target.scrollIntoView()
    }
  },
  { flush: 'post' },
)
const managedRulesUrl = new URL('./autofallback/rules', window.location.href)
const subscriptionsUrl = new URL('./autofallback/subscriptions', window.location.href)
const previewOpen = ref(false)
const previewWorking = ref(false)
const previewTarget = ref<ManagedPreview>()
const previewResult = ref<SubscriptionPreview>()
const previewError = ref('')
const job = ref('')
const waiting = ref(false)
const readable = ref({ subscriptions: false, rules: false, nodes: false })
const error = ref('')
let reloadAfter = 0

const busy = computed(() => waiting.value || !!job.value || !!state.value?.busy)
const hasReadControls = ref(false)
const loadError = computed(() => hasReadControls.value &&
  (!readable.value.subscriptions || !readable.value.rules || !readable.value.nodes))
const pending = computed(() => state.value?.pending || subscriptions.value?.pending || rules.value?.pending || nodes.value?.pending)
const activeRevision = computed(() => nodes.value?.activeRevision ?? rules.value?.activeRevision ?? subscriptions.value?.activeRevision)
const draftRevision = computed(() => readable.value.subscriptions && readable.value.rules &&
  subscriptions.value?.revision === rules.value?.revision ? rules.value?.revision : undefined)

class RequestError extends Error {
  constructor(readonly status: number, message: string) { super(message) }
}

async function request<T>(url: URL, body?: object, timeout = 5000): Promise<T> {
  const response = await fetch(url, {
    method: body ? 'POST' : 'GET',
    headers: {
      Authorization: `Bearer ${credential.value}`,
      ...(body ? { 'Content-Type': 'application/json' } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
    cache: 'no-store',
    redirect: 'error',
    signal: AbortSignal.timeout(timeout),
  })
  if (response.status === 401) {
    state.value = undefined
    subscriptions.value = undefined
    rules.value = undefined
    nodes.value = undefined
    readable.value = { subscriptions: false, rules: false, nodes: false }
    hasReadControls.value = false
    previewOpen.value = false
    previewTarget.value = undefined
    job.value = ''
    error.value = t('unauthorizedTip')
    throw new Error(error.value)
  }
  if (response.status === 404 && url.pathname === managedCoreUrl.pathname) job.value = ''
  if (response.status === 204 && body) return {} as T
  const data = await response.json().catch(() => null)
  if (!response.ok || !data) throw new RequestError(response.status, data?.error || t('managedCoreUnavailable'))
  return data
}

function isRevision(data?: ManagedRevision) {
  return Number.isInteger(data?.revision) && Number.isInteger(data?.activeRevision)
}

async function reloadControls() {
  const [nextSubscriptions, nextRules, nextNodes] = await Promise.allSettled([
    request<ManagedSourceState>(subscriptionsUrl),
    request<ManagedRulesState>(managedRulesUrl),
    request<ManagedNodesState>(managedNodesUrl),
  ])
  reloadAfter = Date.now() + 8000
  if (!state.value) return
  const validSubscriptions = nextSubscriptions.status === 'fulfilled' &&
    isRevision(nextSubscriptions.value) && Array.isArray(nextSubscriptions.value.groups)
  const validRules = nextRules.status === 'fulfilled' && isRevision(nextRules.value) &&
    Array.isArray(nextRules.value.groups) && Array.isArray(nextRules.value.localRules)
  const validNodes = nextNodes.status === 'fulfilled' && isRevision(nextNodes.value) && Array.isArray(nextNodes.value.nodes)
  if (validSubscriptions) {
    subscriptions.value = nextSubscriptions.value
  }
  if (validRules) {
    rules.value = nextRules.value
  }
  if (validNodes) {
    nodes.value = nextNodes.value
  }
  readable.value = { subscriptions: validSubscriptions, rules: validRules, nodes: validNodes }
  hasReadControls.value = true
}

async function refresh() {
  if (waiting.value || !credential.value) return
  waiting.value = true
  if (!state.value) error.value = ''
  try {
    const url = new URL(managedCoreUrl)
    if (job.value) url.searchParams.set('job', job.value)
    const previous = state.value
    const next = await request<CoreState>(url)
    state.value = next
    const finished = next.job && next.job.status !== 'running'
    if (finished) {
      if (next.job?.status !== 'ok' && next.job?.message) error.value = next.job.message
      job.value = ''
    }
    if (!previous || finished || previous.pending !== next.pending || Date.now() >= reloadAfter) {
      await reloadControls()
    }
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : t('managedCoreUnavailable')
  } finally {
    waiting.value = false
  }
}

async function mutate(url: URL, body: object, timeout?: number) {
  if (busy.value) return false
  error.value = ''
  waiting.value = true
  try {
    const result = await request<{ job?: string | null }>(url, body, timeout)
    job.value = result.job || ''
    if (!job.value) await reloadControls()
    return true
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : t('managedCoreUnavailable')
    if (cause instanceof RequestError && cause.status === 409) await reloadControls()
    return false
  } finally {
    waiting.value = false
    if (job.value) void refresh()
  }
}

function run(action: Lifecycle) {
  if (action !== 'start' && !window.confirm(t('managedCoreConfirm'))) return
  void mutate(managedCoreUrl, action === 'upgrade' ? { action, version: version.value } : { action })
}

function applyDraft() {
  const revision = draftRevision.value
  if (revision !== undefined) void mutate(managedCoreUrl, { action: 'apply', revision })
}

function changeSubscriptions(change: ManagedSourceChange) {
  const revision = readable.value.subscriptions ? subscriptions.value?.revision : undefined
  return revision === undefined ? Promise.resolve(false) : mutate(subscriptionsUrl, { ...change, revision })
}

function changeRules(change: ManagedSourceChange) {
  const revision = readable.value.rules ? rules.value?.revision : undefined
  return revision === undefined ? Promise.resolve(false) : mutate(managedRulesUrl, { ...change, revision })
}

function saveLocalRules(entries: string[]) {
  const revision = readable.value.rules ? rules.value?.revision : undefined
  return revision === undefined ? Promise.resolve(false) : mutate(managedRulesUrl, { action: 'local-rules', rules: entries, revision })
}

function changeNode(change: ManagedNodeChange) {
  const revision = readable.value.nodes ? nodes.value?.revision : undefined
  if (revision !== undefined) void mutate(managedNodesUrl, { ...change, revision }, 60000)
}

async function previewSubscription(body: ManagedPreview) {
  const revision = readable.value.subscriptions ? subscriptions.value?.revision : undefined
  if (previewWorking.value || revision === undefined) return
  previewTarget.value = body
  previewResult.value = undefined
  previewError.value = ''
  previewWorking.value = true
  previewOpen.value = true
  try {
    previewResult.value = await request<SubscriptionPreview>(subscriptionsUrl, { ...body, revision }, 60000)
  } catch (cause) {
    previewError.value = cause instanceof Error ? cause.message : t('managedCoreUnavailable')
  } finally {
    previewWorking.value = false
  }
}

watch(previewOpen, (open) => {
  if (!open) previewTarget.value = undefined
})

onMounted(refresh)
useIntervalFn(() => { if (state.value || job.value) void refresh() }, 1500)
</script>
