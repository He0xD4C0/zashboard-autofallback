<template>
  <DialogWrapper
    v-model="open"
    :title="t('managedRulePreviewTitle')"
    box-class="w-[calc(100%-1rem)] max-w-4xl"
  >
    <div class="space-y-4">
      <p
        v-if="loading"
        role="status"
      >
        {{ t('managedRulePreviewLoading') }}
      </p>
      <p
        v-if="error"
        class="text-error wrap-anywhere"
        role="alert"
      >
        {{ error }}
      </p>
      <template v-if="preview">
        <p>{{ t('managedRulePreviewVersions', preview) }}</p>
        <p>
          {{
            t(
              preview.subscriptionsPending
                ? 'managedPreviewWithSubscriptions'
                : 'managedPreviewRulesOnly',
            )
          }}
        </p>
        <ul
          v-if="preview.warnings.length"
          class="text-warning list-disc space-y-1 ps-5"
        >
          <li
            v-for="(warning, index) in preview.warnings"
            :key="index"
          >
            {{
              t('managedPreviewCachedSource', {
                name: [warning.group, warning.source].filter(Boolean).join(' / '),
              })
            }}
          </li>
        </ul>
        <ManagedRuleConflicts :conflicts="preview.conflicts" />
        <div
          v-if="preview.diff.length"
          role="region"
          tabindex="0"
          :aria-label="t('managedPreviewChanges')"
          class="overflow-x-auto"
        >
          <table class="table-sm table">
            <caption class="text-start font-medium">
              {{
                t('managedPreviewChanges')
              }}
            </caption>
            <thead>
              <tr>
                <th scope="col">{{ t('managedPreviewChange') }}</th>
                <th scope="col">{{ t('managedPreviewBefore') }}</th>
                <th scope="col">{{ t('managedPreviewAfter') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="(entry, index) in preview.diff"
                :key="index"
              >
                <td>
                  {{
                    entry.changes.map((change) => t('managedPreviewChange_' + change)).join(' · ')
                  }}
                </td>
                <td class="min-w-36 wrap-anywhere">{{ describe(entry.before) }}</td>
                <td class="min-w-36 wrap-anywhere">{{ describe(entry.after) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p v-else>{{ t('managedPreviewNoChanges') }}</p>
        <details>
          <summary>{{ t('managedPreviewFullOrder', { count: preview.rows.length }) }}</summary>
          <div
            role="region"
            tabindex="0"
            :aria-label="t('managedPreviewFullOrder', { count: preview.rows.length })"
            class="overflow-x-auto"
          >
            <table class="table-sm table">
              <thead>
                <tr>
                  <th scope="col">#</th>
                  <th scope="col">{{ t('managedRulesCurrent') }}</th>
                  <th scope="col">{{ t('rules') }}</th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="row in preview.rows"
                  :key="row.position"
                >
                  <th scope="row">{{ row.position }}</th>
                  <td>{{ origin(row) }}</td>
                  <td class="min-w-36 wrap-anywhere">
                    <code>{{ row.rule }}</code>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </details>
        <p
          v-if="stale"
          role="status"
        >
          {{ t('managedPreviewStale') }}
        </p>
      </template>
      <div class="flex flex-wrap gap-2">
        <button
          v-if="error || stale"
          type="button"
          class="btn min-h-11"
          :disabled="loading || !canApply"
          @click="generate"
        >
          {{ t('managedPreviewRegenerate') }}
        </button>
        <button
          v-if="preview"
          type="button"
          class="btn btn-primary min-h-11"
          :disabled="loading || applying || stale || !!error || !canApply"
          @click="confirm"
        >
          {{ t('managedPreviewConfirm') }}
        </button>
      </div>
    </div>
  </DialogWrapper>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onDeactivated, ref, shallowRef, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { managedCoreUrl } from '@/helper/managed-core'
import { managedErrorMessage, requestManaged } from '@/composables/use-managed-core'
import type { RuleMergePreview, RulePreviewRow } from '@/types/managed-panel'
import DialogWrapper from '@/components/common/DialogWrapper.vue'
import ManagedRuleConflicts from './ManagedRuleConflicts.vue'

const props = defineProps<{
  revision?: number
  activeRevision?: number
  canApply: boolean
  apply: (previewId: string, revision: number) => Promise<boolean>
  applyError: string
}>()
const open = defineModel<boolean>()
const { t } = useI18n()
const preview = shallowRef<RuleMergePreview>()
const loading = ref(false)
const applying = ref(false)
const error = ref('')
const expired = ref(false)
const stale = computed(
  () =>
    !!preview.value &&
    (expired.value ||
      preview.value.revision !== props.revision ||
      preview.value.activeRevision !== props.activeRevision),
)
let generation = 0
let expiration: number | undefined

function origin(row: RulePreviewRow) {
  return [t('managedPreviewKind_' + row.kind), row.groupName, row.localIndex]
    .filter(Boolean)
    .join(' · ')
}

function describe(row: RulePreviewRow | null) {
  return row
    ? [
        row.position,
        origin(row),
        row.rule,
        row.providerCount !== undefined
          ? t('managedPreviewEntryCount', { count: row.providerCount })
          : '',
      ]
        .filter(Boolean)
        .join(' · ')
    : '—'
}

async function generate() {
  if (!props.canApply || props.revision === undefined) return
  const revision = props.revision
  const request = ++generation
  window.clearTimeout(expiration)
  loading.value = true
  error.value = ''
  expired.value = false
  preview.value = undefined
  try {
    const { job } = await requestManaged<{ job: string }>(managedCoreUrl, {
      action: 'preview-rules',
      revision,
    })
    const url = new URL(managedCoreUrl)
    url.searchParams.set('job', job)
    while (open.value && request === generation) {
      const state = await requestManaged<{
        job: { status: string; message: string; result?: RuleMergePreview }
      }>(url)
      if (!open.value || request !== generation) return
      if (state.job.status === 'ok' && state.job.result) {
        preview.value = state.job.result
        expiration = window.setTimeout(
          () => (expired.value = true),
          preview.value.ttlSeconds * 1000,
        )
        return
      }
      if (state.job.status !== 'running') {
        error.value = state.job.message || t('managedCoreUnavailable')
        return
      }
      await new Promise((resolve) => window.setTimeout(resolve, 750))
    }
  } catch (cause) {
    if (request === generation) error.value = managedErrorMessage(cause)
  } finally {
    if (request === generation) loading.value = false
  }
}

async function confirm() {
  if (!preview.value || stale.value || !props.canApply || applying.value) return
  const request = generation
  applying.value = true
  try {
    if (await props.apply(preview.value.previewId, preview.value.revision)) {
      if (generation === request) open.value = false
    } else if (generation === request) {
      error.value = props.applyError || t('managedPreviewStale')
    }
  } finally {
    applying.value = false
  }
}

function stop() {
  generation++
  window.clearTimeout(expiration)
  loading.value = false
}
watch(open, (value) => (value ? void generate() : stop()))
onDeactivated(() => {
  open.value = false
  stop()
})
onBeforeUnmount(stop)
</script>
