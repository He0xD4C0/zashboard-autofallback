<template>
  <main class="mx-auto w-full max-w-2xl overflow-auto p-5">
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
        <button class="btn btn-sm" :disabled="!!job || waiting || state.status === 'running'"
          @click="run('start')">{{ t('managedCoreStart') }}</button>
        <button class="btn btn-sm" :disabled="!!job || waiting || state.status !== 'running'"
          @click="run('stop')">{{ t('managedCoreStop') }}</button>
        <button class="btn btn-sm" :disabled="!!job || waiting || state.status !== 'running'"
          @click="run('restart')">{{ t('restartCore') }}</button>
        <button class="btn btn-sm" :disabled="!!job || waiting || !state.previous"
          @click="run('rollback')">{{ t('managedCoreRollback') }}</button>
      </div>
      <form class="flex flex-wrap items-end gap-2" @submit.prevent="run('upgrade')">
        <label class="form-control">
          <span class="mb-1 text-sm">{{ t('managedCoreRelease') }}</span>
          <input v-model.trim="version" class="input input-bordered" placeholder="v1.19.33"
            pattern="v[0-9]+\.[0-9]+\.[0-9]+" required />
        </label>
        <button class="btn btn-primary" :disabled="!!job || waiting">{{ t('upgradeCore') }}</button>
      </form>

      <section v-if="subscriptionPool" class="mt-6 space-y-3">
        <h2 class="font-semibold">{{ t('managedSubscriptions') }}</h2>
        <ul v-if="subscriptionPool.subscriptions.length" class="divide-y divide-base-300">
          <li v-for="source in subscriptionPool.subscriptions" :key="source.name" class="py-2">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <div class="min-w-0">
                <div class="break-all font-medium">{{ source.name }}</div>
                <div class="break-all text-xs opacity-70">
                  {{ source.host }} · {{ t(source.enabled ? 'managedSubscriptionEnabled' : 'managedSubscriptionDisabled') }}
                  <span v-if="source.cached"> · {{ t('managedSubscriptionCached') }}</span>
                </div>
              </div>
              <div class="flex flex-wrap gap-2">
                <button class="btn btn-sm" :disabled="previewWorking"
                  @click="previewSubscription({ action: 'preview', name: source.name })">
                  {{ t('managedSubscriptionTestNodes') }}
                </button>
                <button class="btn btn-sm" :disabled="!!job || waiting || state.busy"
                  :aria-expanded="editingSubscription === source.name"
                  @click="startSubscriptionEdit(source.name)">
                  {{ t('managedSubscriptionEdit') }}
                </button>
                <button class="btn btn-sm" :disabled="!!job || waiting || state.busy"
                  @click="updateSubscription({ action: source.enabled ? 'disable' : 'enable', name: source.name })">
                  {{ t(source.enabled ? 'managedSubscriptionDisable' : 'managedSubscriptionEnable') }}
                </button>
                <button class="btn btn-sm btn-ghost text-error" :disabled="!!job || waiting || state.busy"
                  @click="updateSubscription({ action: 'delete', name: source.name })">{{ t('delete') }}</button>
              </div>
            </div>
            <form v-if="editingSubscription === source.name" class="mt-2 flex flex-wrap items-end gap-2"
              @submit.prevent="updateSubscription({ action: 'edit', name: source.name, url: subscriptionEditUrl })">
              <label class="form-control min-w-40 flex-1">
                <span class="mb-1 text-sm">{{ t('managedSubscriptionUrl') }}</span>
                <input v-model.trim="subscriptionEditUrl" class="input input-bordered w-full" type="url"
                  autocomplete="off" maxlength="2048" required />
              </label>
              <button type="button" class="btn" :disabled="previewWorking"
                @click="previewDraft($event, source.name, subscriptionEditUrl)">
                {{ t('managedSubscriptionPreviewLink') }}
              </button>
              <button type="submit" class="btn btn-primary" :disabled="!!job || waiting || state.busy">
                {{ t('save') }}
              </button>
              <button type="button" class="btn btn-ghost" @click="startSubscriptionEdit('')">
                {{ t('cancel') }}
              </button>
            </form>
          </li>
        </ul>
        <p v-else class="text-sm opacity-70">{{ t('noData') }}</p>
        <form class="flex flex-wrap items-end gap-2" @submit.prevent="addSubscription">
          <label class="form-control">
            <span class="mb-1 text-sm">{{ t('name') }}</span>
            <input v-model.trim="subscriptionName" class="input input-bordered"
              pattern="[a-z0-9][a-z0-9_\x2d]{0,31}" maxlength="32" required />
          </label>
          <label class="form-control min-w-0 flex-1">
            <span class="mb-1 text-sm">{{ t('managedSubscriptionUrl') }}</span>
            <input v-model.trim="subscriptionUrl" class="input input-bordered w-full" type="url"
              autocomplete="off" maxlength="2048" required />
          </label>
          <label class="flex items-center gap-2 text-sm">
            <input v-model="subscriptionEnabled" type="checkbox" class="checkbox checkbox-sm" />
            {{ t('managedSubscriptionEnable') }}
          </label>
          <button type="button" class="btn" :disabled="previewWorking"
            @click="previewDraft($event, subscriptionName, subscriptionUrl)">
            {{ t('managedSubscriptionPreviewLink') }}
          </button>
          <button type="submit" class="btn btn-primary" :disabled="!!job || waiting || state.busy">
            {{ t('managedSubscriptionAdd') }}
          </button>
        </form>
        <div v-if="subscriptionPool.pending" class="flex flex-wrap items-center gap-2 text-sm">
          <p role="status">{{ t('managedSubscriptionPending') }}</p>
          <button v-if="state.status === 'running'" class="btn btn-sm"
            :disabled="!!job || waiting || state.busy" @click="updateSubscription({ action: 'apply' })">
            {{ t('managedSubscriptionApply') }}
          </button>
        </div>
      </section>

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

      <section class="mt-6 space-y-2">
        <h2 class="font-semibold">{{ t('managedRules') }}</h2>
        <p v-if="ruleSource !== undefined" class="text-sm">
          {{ t('managedRulesCurrent') }} {{ ruleSource || t('managedRulesPreset') }}
        </p>
        <form class="flex flex-wrap items-end gap-2" @submit.prevent="run('rules')">
          <label class="form-control min-w-0 flex-1">
            <span class="mb-1 text-sm">{{ t('managedRulesUrl') }}</span>
            <input v-model.trim="rulesUrl" class="input input-bordered w-full" type="url"
              placeholder="https://…" maxlength="1024" required />
          </label>
          <button class="btn btn-primary" :disabled="!!job || waiting || rulesLoading || state.status !== 'running'">
            {{ t('managedRulesUpdate') }}
          </button>
        </form>
        <p v-if="rulesUpdated" class="text-sm text-success" role="status">{{ t('managedRulesSaved') }}</p>
        <form class="space-y-2 pt-3" @submit.prevent="run('local-rules')">
          <label class="form-control">
            <span class="mb-1 text-sm font-medium">{{ t('managedLocalRules') }}</span>
            <textarea
              v-model="localRulesText"
              class="textarea textarea-bordered w-full font-mono"
              aria-describedby="managed-local-rules-help"
              rows="5"
              spellcheck="false"
              placeholder="DOMAIN-SUFFIX,example.com,DIRECT"
              :disabled="!canEditLocalRules"
            />
          </label>
          <p id="managed-local-rules-help" class="text-sm opacity-70">{{ t('managedLocalRulesHelp') }}</p>
          <div v-if="rulesReadError" class="flex flex-wrap items-center gap-2">
            <p class="text-sm text-error" role="alert">{{ t('managedLocalRulesUnavailable') }}</p>
            <button type="button" class="btn btn-sm" :disabled="rulesLoading || waiting || !!job"
              @click="refreshRules()">{{ t('managedLocalRulesRetry') }}</button>
          </div>
          <button class="btn btn-primary" :disabled="!canSaveLocalRules">
            {{ t('managedLocalRulesSave') }}
          </button>
          <p v-if="localRulesUpdated" class="text-sm text-success" role="status">
            {{ t('managedLocalRulesSaved') }}
          </p>
        </form>
      </section>
    </template>

    <p v-if="job" class="mt-4 text-sm" role="status">{{ t('managedCoreWorking') }}</p>
    <p v-if="error || state?.message" class="alert alert-error mt-4" role="alert">
      {{ error || state?.message }}
    </p>
  </main>
</template>

<script setup lang="ts">
import DialogWrapper from '@/components/common/DialogWrapper.vue'
import { ROUTE_NAME } from '@/constant'
import { isManagedBackend, managedCoreUrl } from '@/helper/managed-core'
import { activeBackend, backendList } from '@/store/setup'
import { useIntervalFn } from '@vueuse/core'
import { computed, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'

type CoreMutation =
  | { action: 'start' | 'stop' | 'restart' | 'rollback' }
  | { action: 'upgrade'; version: string }
  | { action: 'rules'; url: string }
  | { action: 'local-rules'; rules: string[] }
type Action = CoreMutation['action']
type SubscriptionMutation =
  | { action: 'add'; name: string; url: string; enabled: boolean }
  | { action: 'edit'; name: string; url: string }
  | { action: 'delete' | 'enable' | 'disable'; name: string }
  | { action: 'apply' }
type SubscriptionPreviewRequest = { action: 'preview'; name: string; url?: string }
type SubscriptionPreview = {
  source: 'fresh' | 'cache'
  nodes: { name: string; type: string; delayMs: number | null }[]
}
type SubscriptionPool = {
  subscriptions: { name: string; enabled: boolean; host: string; cached: boolean }[]
  pending: boolean
}
type CoreState = {
  status: 'running' | 'stopped' | 'starting' | 'stopping' | 'failed'
  current: string | null
  previous: string | null
  message: string
  busy: boolean
  job?: { action: Action | 'refresh'; status: 'running' | 'ok' | 'failed'; message: string }
}

const { t } = useI18n()
const credential = ref(backendList.value.find(isManagedBackend)?.password || '')
const state = ref<CoreState>()
const version = ref('')
const rulesUrl = ref('')
const ruleSource = ref<string>()
const rulesUpdated = ref(false)
const localRulesText = ref('')
const savedLocalRules = ref<string>()
const localRulesUpdated = ref(false)
const localRulesSubmitting = ref(false)
const rulesLoading = ref(false)
const rulesReadError = ref(false)
const managedRulesUrl = new URL('./autofallback/rules', window.location.href)
const subscriptionsUrl = new URL('./autofallback/subscriptions', window.location.href)
const subscriptionPool = ref<SubscriptionPool>()
const subscriptionName = ref('')
const subscriptionUrl = ref('')
const subscriptionEnabled = ref(true)
const editingSubscription = ref('')
const subscriptionEditUrl = ref('')
const previewOpen = ref(false)
const previewWorking = ref(false)
const previewTarget = ref<SubscriptionPreviewRequest>()
const previewResult = ref<SubscriptionPreview>()
const previewError = ref('')
const job = ref('')
const waiting = ref(false)
const error = ref('')
const localRulesDraft = computed(() => localRulesText.value.split('\n')
  .map((line) => line.trim())
  .filter((line) => line && !line.startsWith('#')))
const canEditLocalRules = computed(() => savedLocalRules.value !== undefined && !rulesReadError.value &&
  !rulesLoading.value && !localRulesSubmitting.value && !job.value && !state.value?.busy &&
  state.value?.status === 'running')
const canSaveLocalRules = computed(() => canEditLocalRules.value && !waiting.value &&
  localRulesDraft.value.join('\n') !== savedLocalRules.value)

async function request(
  url: URL,
  body?: CoreMutation | SubscriptionMutation | SubscriptionPreviewRequest,
  timeout = 5000,
) {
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
    subscriptionPool.value = undefined
    savedLocalRules.value = undefined
    localRulesText.value = ''
    ruleSource.value = undefined
    previewOpen.value = false
    startSubscriptionEdit('')
    job.value = ''
    error.value = t('unauthorizedTip')
    throw new Error(error.value)
  }
  if (response.status === 404 && job.value && url.pathname === managedCoreUrl.pathname) {
    job.value = ''
    throw new Error(t('managedCoreUnavailable'))
  }
  const data = await response.json()
  if (!response.ok) throw new Error(data.error || t('managedCoreUnavailable'))
  return data
}

async function refreshRules(replaceDraft = false) {
  if (rulesLoading.value) return
  rulesLoading.value = true
  try {
    const { source, localRules } = await request(managedRulesUrl)
    const currentSource = typeof source === 'string' ? source : ''
    ruleSource.value = currentSource
    rulesUrl.value = currentSource
    if (!Array.isArray(localRules) || !localRules.every((line) => typeof line === 'string')) {
      rulesReadError.value = true
      return
    }
    const hasDraft = savedLocalRules.value !== undefined && localRulesText.value !== savedLocalRules.value
    savedLocalRules.value = localRules.join('\n')
    if (replaceDraft || !hasDraft) localRulesText.value = savedLocalRules.value
    rulesReadError.value = false
  } catch {
    rulesReadError.value = true
  } finally {
    rulesLoading.value = false
  }
}

async function refresh() {
  if (waiting.value || !credential.value) return
  waiting.value = true
  if (!state.value) error.value = ''
  try {
    const url = new URL(managedCoreUrl)
    if (job.value) url.searchParams.set('job', job.value)
    const first = !state.value
    const next: CoreState = await request(url)
    state.value = next
    if (next.job && next.job.status !== 'running') {
      error.value = next.job.message
      rulesUpdated.value = next.job.action === 'rules' && next.job.status === 'ok'
      localRulesUpdated.value = next.job.action === 'local-rules' && next.job.status === 'ok'
      job.value = ''
    }
    if (first || next.job?.status === 'ok' && (next.job.action === 'rules' || next.job.action === 'local-rules')) {
      await refreshRules(next.job?.action === 'local-rules')
      if (!state.value) return
    }
    if (!subscriptionPool.value || subscriptionPool.value.pending || next.job?.action === 'refresh') {
      subscriptionPool.value = await request(subscriptionsUrl)
    }
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : t('managedCoreUnavailable')
  } finally {
    waiting.value = false
  }
}

async function run(action: Action) {
  if (waiting.value || job.value) return
  if (action === 'rules' && rulesLoading.value) return
  if (action === 'local-rules' && !canSaveLocalRules.value) return
  if (action !== 'start' && action !== 'rules' && action !== 'local-rules' &&
    !window.confirm(t('managedCoreConfirm'))) return
  error.value = ''
  rulesUpdated.value = false
  localRulesUpdated.value = false
  localRulesSubmitting.value = action === 'local-rules'
  waiting.value = true
  try {
    let body: CoreMutation
    if (action === 'upgrade') body = { action, version: version.value }
    else if (action === 'rules') body = { action, url: rulesUrl.value }
    else if (action === 'local-rules') body = { action, rules: localRulesDraft.value }
    else body = { action }
    const data = await request(managedCoreUrl, body)
    job.value = data.job
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : t('managedCoreUnavailable')
  } finally {
    localRulesSubmitting.value = false
    waiting.value = false
  }
  void refresh()
}

async function updateSubscription(body: SubscriptionMutation) {
  if (waiting.value || job.value) return
  if (body.action === 'delete' && !window.confirm(t('managedSubscriptionConfirmDelete'))) return
  error.value = ''
  waiting.value = true
  try {
    const data = await request(subscriptionsUrl, body)
    job.value = data.job || ''
    if (body.action === 'add') {
      subscriptionName.value = ''
      subscriptionUrl.value = ''
      subscriptionEnabled.value = true
    }
    if ((body.action === 'edit' || body.action === 'delete') && body.name === editingSubscription.value) {
      startSubscriptionEdit('')
    }
    subscriptionPool.value = await request(subscriptionsUrl)
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : t('managedCoreUnavailable')
  } finally {
    waiting.value = false
  }
  void refresh()
}

function addSubscription() {
  void updateSubscription({
    action: 'add', name: subscriptionName.value, url: subscriptionUrl.value,
    enabled: subscriptionEnabled.value,
  })
}

function startSubscriptionEdit(name: string) {
  if (name && editingSubscription.value === name) return
  editingSubscription.value = name
  subscriptionEditUrl.value = ''
}

function previewDraft(event: MouseEvent, name: string, url: string) {
  const button = event.currentTarget as HTMLButtonElement
  if (button.form?.reportValidity()) {
    void previewSubscription({ action: 'preview', name, url })
  }
}

async function previewSubscription(body: SubscriptionPreviewRequest) {
  if (previewWorking.value) return
  previewTarget.value = body
  previewResult.value = undefined
  previewError.value = ''
  previewWorking.value = true
  previewOpen.value = true
  try {
    previewResult.value = await request(subscriptionsUrl, body, 60000)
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
