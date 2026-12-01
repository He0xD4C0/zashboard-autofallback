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
      @apply="apply"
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
      aria-labelledby="subscription-preview-title"
      class="subscription-preview rounded-box border-base-300 bg-base-100 text-base-content m-auto max-h-[85dvh] w-[calc(100%-2rem)] max-w-2xl overflow-y-auto border p-0 shadow-xl"
      @close="previewTarget = undefined"
    >
      <header
        class="border-base-300 bg-base-100 sticky top-0 flex items-start justify-between gap-3 border-b px-4 py-2"
      >
        <h1
          id="subscription-preview-title"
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
      <div class="space-y-3 p-4">
        <p
          v-if="previewWorking"
          role="status"
        >
          {{ t('managedSubscriptionTesting') }}
        </p>
        <p
          v-else-if="previewError"
          class="alert alert-error"
          role="alert"
        >
          {{ previewError }}
        </p>
        <template v-else-if="previewResult">
          <p
            v-if="previewResult.source === 'cache'"
            class="text-sm opacity-70"
          >
            {{ t('managedSubscriptionPreviewCached') }}
          </p>
          <template v-if="previewResult.nodes.length">
            <p role="status">
              {{
                t('managedSubscriptionReachableCount', {
                  reachable,
                  total: previewResult.nodes.length,
                })
              }}
            </p>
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
          <p
            v-else
            role="status"
          >
            {{ t('managedSubscriptionNoNodes') }}
          </p>
        </template>
        <button
          v-if="previewTarget && !previewWorking"
          type="button"
          class="btn min-h-12"
          @click="previewSubscription(previewTarget)"
        >
          {{ t('managedSubscriptionRetest') }}
        </button>
      </div>
    </dialog>
  </main>
</template>

<script setup lang="ts">
import ManagedDraftStatus from '@/components/managed/ManagedDraftStatus.vue'
import ManagedSourceGroups from '@/components/managed/ManagedSourceGroups.vue'
import { managedErrorMessage, requestManaged } from '@/composables/use-managed-core'
import { useManagedSourceDraft } from '@/composables/use-managed-source-draft'
import type { ManagedPreview } from '@/types/managed-panel'
import { XMarkIcon } from '@heroicons/vue/24/outline'
import { computed, nextTick, onDeactivated, ref, shallowRef } from 'vue'
import { useI18n } from 'vue-i18n'

defineOptions({ name: 'SubscriptionsPage' })

type SubscriptionPreview = {
  source: 'fresh' | 'cache'
  nodes: { name: string; type: string; delayMs: number | null }[]
}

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
const previewWorking = ref(false)
const previewTarget = ref<ManagedPreview>()
const previewResult = shallowRef<SubscriptionPreview>()
const previewError = ref('')
const reachable = computed(
  () => previewResult.value?.nodes.filter((node) => node.delayMs !== null).length ?? 0,
)

function retry() {
  void refreshCore()
  void reload()
}

async function previewSubscription(change: ManagedPreview) {
  const revision = source.value?.revision
  if (previewWorking.value || revision === undefined || sourceError.value) return
  previewTarget.value = change
  previewResult.value = undefined
  previewError.value = ''
  previewWorking.value = true
  await nextTick()
  try {
    const dialog = previewDialog.value
    if (!visible.value || !dialog) return
    if (!dialog.open) dialog.showModal()
    previewResult.value = await requestManaged<SubscriptionPreview>(
      url,
      { ...change, revision },
      60000,
    )
  } catch (cause) {
    previewError.value = managedErrorMessage(cause)
  } finally {
    previewWorking.value = false
  }
}

onDeactivated(() => previewDialog.value?.close())
</script>

<style scoped>
.subscription-preview:modal {
  overscroll-behavior: contain;
}

.subscription-preview::backdrop {
  overflow: hidden;
  overscroll-behavior: contain;
  background: rgb(0 0 0 / 56%);
}
</style>
