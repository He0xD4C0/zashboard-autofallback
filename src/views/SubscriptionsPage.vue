<template>
  <main class="mx-auto w-full max-w-4xl min-w-0 space-y-5 p-5 pb-24 md:pb-5">
    <h1 class="text-2xl font-semibold">{{ t('subscriptions') }}</h1>
    <ManagedDraftStatus
      :state="state"
      :can-apply="canApply"
      :loading="loading"
      :working="!!working"
      :read-error="readError || sourceError"
      :error="draftError"
      :apply="apply"
      @retry="retry"
    />
    <p
      v-if="state && !source && !sourceError"
      class="text-sm"
      role="status"
    >
      {{ t('backendConnecting') }}
    </p>
    <ManagedSourceGroups
      v-if="source"
      kind="subscriptions"
      :groups="source.groups"
      :disabled="disabled"
      :preview-busy="previewWorking"
      :mutate="mutate"
      @preview="previewSubscription"
    />

    <dialog
      ref="previewDialog"
      :aria-labelledby="previewTitleId"
      class="subscription-preview rounded-box border-base-300 bg-base-100 text-base-content m-auto max-h-[85dvh] w-[calc(100%-2rem)] max-w-2xl overflow-hidden border p-0 shadow-xl"
      @close="handlePreviewClose"
    >
      <header
        class="border-base-300 flex items-start justify-between gap-3 border-b px-4 py-2"
      >
        <h1
          :id="previewTitleId"
          class="my-2 font-semibold wrap-anywhere"
        >
          {{ t('managedSubscriptionPreviewTitle', { name: previewTarget?.name || '' }) }}
        </h1>
        <form method="dialog">
          <button
            type="submit"
            class="btn btn-ghost min-h-12 min-w-12"
            :aria-label="t('close')"
            autofocus
          >
            <XMarkIcon
              class="size-5"
              aria-hidden="true"
            />
          </button>
        </form>
      </header>
      <div
        class="min-h-0 space-y-3 overflow-y-auto overscroll-contain p-4"
        role="region"
        :aria-labelledby="previewTitleId"
        tabindex="0"
      >
        <p role="status" class="text-sm">{{ previewStatus }}</p>
        <ManagedSubscriptionDetails
          :attempt="previewAttempt"
          :show-usage="previewAttempt?.status === 'error' && !previewResult"
          announce
        />
        <template v-if="previewResult">
          <h2 v-if="showingPrevious" class="font-semibold">{{ t('managedSubPreviewPreviousResult') }}</h2>
          <ManagedSubscriptionDetails
            :downloaded-at="previewResult.sourceCheckedAt"
            :last-preview="showingPrevious ? previousSummary : undefined"
            :usage="previewResult.usage"
            :usage-recorded="previewResult.usageRecorded"
            :read-failed="previewAttempt?.issue?.stage === 'download' || previewAttempt?.issue?.stage === 'parse'"
            show-usage
          />
          <p
            v-if="!showingPrevious"
            class="text-sm opacity-70"
          >
            {{ t(previewResult.source === 'cache' ? 'managedSubPreviewSourceCached' : 'managedSubPreviewSourceFresh') }}
          </p>
          <template v-if="previewResult.nodes.length">
            <table class="table-sm table w-full table-fixed">
              <thead>
                <tr>
                  <th
                    class="w-1/2"
                    scope="col"
                  >
                    {{ t('name') }}
                  </th>
                  <th scope="col">{{ t('type') }}</th>
                  <th scope="col">{{ t('latency') }}</th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="(node, index) in previewResult.nodes"
                  :key="index"
                >
                  <th
                    class="font-medium wrap-anywhere"
                    scope="row"
                  >
                    {{ node.name }}
                  </th>
                  <td class="wrap-anywhere">{{ node.type || '—' }}</td>
                  <td
                    class="wrap-anywhere"
                    :class="node.delayMs === null ? 'text-error' : 'text-success'"
                  >
                    {{
                      node.delayMs === null
                        ? t('managedSubscriptionUnreachable')
                        : node.delayMs + ' ms'
                    }}
                  </td>
                </tr>
              </tbody>
            </table>
          </template>
        </template>
        <button
          v-if="previewTarget"
          type="button"
          class="btn min-h-12"
          :aria-disabled="previewWorking || undefined"
          @click="retryPreview"
        >
          {{ t(previewAttempt?.status === 'error' ? 'retry' : 'managedSubscriptionRetest') }}
        </button>
      </div>
    </dialog>
  </main>
</template>

<script setup lang="ts">
import ManagedDraftStatus from '@/components/managed/ManagedDraftStatus.vue'
import ManagedSourceGroups from '@/components/managed/ManagedSourceGroups.vue'
import ManagedSubscriptionDetails from '@/components/managed/ManagedSubscriptionDetails.vue'
import { managedErrorResponse, requestManaged } from '@/composables/use-managed-core'
import { useManagedSourceDraft } from '@/composables/use-managed-source-draft'
import type {
  ManagedPreview,
  ManagedSubscriptionPreview,
  ManagedSubscriptionPreviewAttempt,
  ManagedSubscriptionPreviewFailure,
} from '@/types/managed-panel'
import { XMarkIcon } from '@heroicons/vue/24/outline'
import { computed, nextTick, onDeactivated, ref, shallowRef, useId } from 'vue'
import { useI18n } from 'vue-i18n'

defineOptions({ name: 'SubscriptionsPage' })

const { t } = useI18n()
const {
  state,
  loading,
  readError,
  draftError,
  working,
  source,
  sourceError,
  disabled,
  canApply,
  mutate,
  apply,
  reload,
  refreshCore,
  url,
  visible,
} = useManagedSourceDraft('subscriptions')

const previewDialog = ref<HTMLDialogElement>()
const previewTitleId = useId()
const previewWorking = ref(false)
const previewTarget = shallowRef<ManagedPreview>()
const previewResult = shallowRef<ManagedSubscriptionPreview>()
const previewAttempt = shallowRef<ManagedSubscriptionPreviewAttempt>()
const showingPrevious = computed(
  () => previewWorking.value || previewAttempt.value?.status === 'error',
)
const reachable = computed(
  () => previewResult.value?.nodes.filter((node) => node.delayMs !== null).length ?? 0,
)
const previousSummary = computed(() => {
  const result = previewResult.value
  if (!result?.checkedAt) return undefined
  return { source: result.source, checkedAt: result.checkedAt, reachable: reachable.value, total: result.nodes.length }
})
const previewStatus = computed(() => {
  if (previewWorking.value) return t('managedSubPreviewWorking')
  if (previewAttempt.value?.status === 'error' || !previewResult.value) return ''
  const total = previewResult.value.nodes.length
  return total
    ? t('managedSubscriptionReachableCount', { reachable: reachable.value, total })
    : t('managedSubscriptionNoNodes')
})

function retry() {
  void refreshCore()
  void reload()
}

function clearPreview() {
  previewTarget.value = undefined
  previewResult.value = undefined
  previewAttempt.value = undefined
}

function handlePreviewClose() {
  if (!previewDialog.value?.open) clearPreview()
}

function retryPreview() {
  if (previewTarget.value) void previewSubscription(previewTarget.value)
}

function isPreviewResult(value?: ManagedSubscriptionPreview): value is ManagedSubscriptionPreview {
  return (value?.source === 'fresh' || value?.source === 'cache') &&
    Array.isArray(value.nodes) &&
    value.nodes.every((node) =>
      typeof node?.name === 'string' && typeof node.type === 'string' &&
      (node.delayMs === null || Number.isFinite(node.delayMs)),
    )
}

async function previewSubscription(change: ManagedPreview) {
  const revision = source.value?.revision
  if (previewWorking.value || revision === undefined || sourceError.value) return
  if (previewTarget.value !== change) previewResult.value = undefined
  previewTarget.value = change
  previewAttempt.value = undefined
  previewWorking.value = true
  const startedAt = performance.now()
  const elapsed = () => Math.round(performance.now() - startedAt)
  const isCurrent = () => previewTarget.value === change && previewDialog.value?.open
  await nextTick()
  try {
    const dialog = previewDialog.value
    if (!visible.value || !dialog) return
    if (!dialog.open) dialog.showModal()
    const result = await requestManaged<ManagedSubscriptionPreview>(
      url,
      { ...change, revision },
      90000,
    )
    if (!isPreviewResult(result)) throw new Error('Invalid preview response')
    if (isCurrent()) {
      const checkedAt = result.checkedAt ?? new Date().toISOString()
      previewResult.value = { ...result, checkedAt }
      previewAttempt.value = {
        status: 'ok',
        checkedAt,
        elapsedMs: result.elapsedMs ?? elapsed(),
        source: result.source,
        issue: result.warning,
      }
    }
  } catch (cause) {
    if (isCurrent()) {
      const response = managedErrorResponse(cause) as ManagedSubscriptionPreviewFailure | undefined
      const timedOut = cause instanceof DOMException && cause.name === 'TimeoutError'
      previewAttempt.value = {
        status: 'error',
        checkedAt: response?.checkedAt ?? new Date().toISOString(),
        elapsedMs: response?.elapsedMs ?? elapsed(),
        issue: response?.issue ?? { stage: 'request', code: timedOut ? 'timeout' : 'request_failed' },
      }
      if (isPreviewResult(response?.lastResult)) previewResult.value = response.lastResult
    }
  } finally {
    previewWorking.value = false
    if (visible.value && change.id && !change.url) void reload()
  }
}

onDeactivated(() => {
  previewDialog.value?.close()
  clearPreview()
})
</script>

<style scoped>
.subscription-preview:modal {
  display: grid;
  grid-template-rows: auto minmax(0, 1fr);
}

.subscription-preview::backdrop {
  overflow: hidden;
  overscroll-behavior: contain;
  background: rgb(0 0 0 / 56%);
}
</style>
