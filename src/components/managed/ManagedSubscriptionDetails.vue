<template>
  <dl
    v-if="showUsage || downloaded || attempted || previewed"
    class="flex flex-wrap gap-x-4 gap-y-1 text-sm"
  >
    <div v-if="showUsage">
      <dt class="text-xs opacity-80">{{ t('managedSubPreviewTraffic') }}</dt>
      <dd>{{ traffic || t('managedSubPreviewMetadataUnavailable') }}</dd>
    </div>
    <div v-if="showUsage">
      <dt class="text-xs opacity-80">{{ t('managedSubPreviewRemainingTraffic') }}</dt>
      <dd>{{ remaining || t('managedSubPreviewMetadataUnavailable') }}</dd>
    </div>
    <div v-if="showUsage">
      <dt class="text-xs opacity-80">{{ t('managedSubPreviewExpiresAt') }}</dt>
      <dd>
        <time v-if="expiry" :datetime="usage?.expiresAt">{{ expiry }}</time>
        <template v-else>{{ t('managedSubPreviewMetadataUnavailable') }}</template>
      </dd>
    </div>
    <div v-if="downloaded">
      <dt class="text-xs opacity-80">{{ t('managedSubPreviewDownloadedAt') }}</dt>
      <dd><time :datetime="downloadedAt ?? undefined">{{ downloaded }}</time></dd>
    </div>
    <div v-if="lastPreview && previewed">
      <dt class="text-xs opacity-80">{{ t('managedSubPreviewResultAt') }}</dt>
      <dd class="flex flex-wrap items-baseline gap-x-2">
        <time :datetime="lastPreview.checkedAt">{{ previewed }}</time>
        <span>{{ t(lastPreview.source === 'cache' ? 'managedSubPreviewSourceCached' : 'managedSubPreviewSourceFresh') }}</span>
        <span>{{ t('managedSubscriptionReachableCount', { reachable: lastPreview.reachable, total: lastPreview.total }) }}</span>
      </dd>
    </div>
    <div v-if="attempted">
      <dt class="text-xs opacity-80">{{ t('managedSubPreviewAttemptAt') }}</dt>
      <dd class="flex flex-wrap items-baseline gap-x-2">
        <time :datetime="attempt?.checkedAt">{{ attempted }}</time>
        <span v-if="duration">{{ t('managedSubPreviewDuration', { duration }) }}</span>
      </dd>
    </div>
  </dl>
  <p v-if="metadataNote" class="text-xs opacity-80">{{ metadataNote }}</p>
  <p v-if="showUsage && downloadFailed && downloaded && usage" class="text-xs opacity-80">
    {{ t('managedSubPreviewMetadataStale') }}
  </p>
  <p
    v-if="issue"
    :class="{
      'alert alert-error': announce && attempt?.status === 'error',
      'border-warning border-s-2 ps-2': attempt?.status === 'ok',
      'text-error': !announce && attempt?.status === 'error',
    }"
    class="flex flex-wrap gap-x-2 text-sm"
    :role="announce ? (attempt?.status === 'error' ? 'alert' : 'status') : undefined"
  >
    <span class="font-medium">{{ issue.stage }}</span>
    <span>{{ issue.message }}</span>
    <span v-if="issue.status">HTTP {{ issue.status }}</span>
  </p>
</template>

<script setup lang="ts">
import { prettyBytesHelper } from '@/helper/utils'
import type {
  ManagedSubscriptionPreviewAttempt,
  ManagedSubscriptionPreviewIssue,
  ManagedSubscriptionPreviewSummary,
  ManagedSubscriptionUsage,
} from '@/types/managed-panel'
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'

const props = defineProps<{
  usage?: ManagedSubscriptionUsage | null
  usageRecorded?: boolean
  showUsage?: boolean
  readFailed?: boolean
  downloadedAt?: string | null
  lastPreview?: ManagedSubscriptionPreviewSummary | null
  attempt?: ManagedSubscriptionPreviewAttempt | null
  announce?: boolean
}>()

const { t, locale } = useI18n()
const datetime = computed(() => new Intl.DateTimeFormat(locale.value, {
  dateStyle: 'medium',
  timeStyle: 'short',
}))
const seconds = computed(() => new Intl.NumberFormat(locale.value, {
  style: 'unit',
  unit: 'second',
  maximumFractionDigits: 1,
}))
const stages: Record<ManagedSubscriptionPreviewIssue['stage'], string> = {
  request: 'managedSubPreviewStageRequest',
  download: 'managedSubPreviewStageDownload',
  parse: 'managedSubPreviewStageParse',
  startup: 'managedSubPreviewStageStartup',
  probe: 'managedSubPreviewStageProbe',
}
const messages: Record<ManagedSubscriptionPreviewIssue['code'], string> = {
  invalid_request: 'managedSubPreviewIssueInvalidRequest',
  request_failed: 'managedSubPreviewIssueRequestFailed',
  busy: 'managedSubPreviewIssueBusy',
  shutdown: 'managedSubPreviewIssueShutdown',
  timeout: 'managedSubPreviewIssueTimeout',
  http_error: 'managedSubPreviewIssueHttp',
  too_large: 'managedSubPreviewIssueSize',
  download_failed: 'managedSubPreviewIssueDownload',
  invalid_source: 'managedSubPreviewIssueSource',
  core_unavailable: 'managedSubPreviewIssueCore',
  probe_unavailable: 'managedSubPreviewIssueProbe',
}

function date(value?: string | null) {
  const timestamp = value ? Date.parse(value) : NaN
  return Number.isFinite(timestamp) ? datetime.value.format(timestamp) : undefined
}

function isAmount(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value) && value >= 0
}

const downloaded = computed(() => date(props.downloadedAt))
const expiry = computed(() => date(props.usage?.expiresAt))
const attempted = computed(() => date(props.attempt?.checkedAt))
const previewed = computed(() => date(props.lastPreview?.checkedAt))
const duration = computed(() => {
  const elapsed = props.attempt?.elapsedMs
  return isAmount(elapsed) ? seconds.value.format(elapsed / 1000) : undefined
})
const downloadFailed = computed(() => {
  const stage = props.attempt?.issue?.stage
  return props.readFailed || stage === 'download' || stage === 'parse'
})
const traffic = computed(() => {
  const { uploadBytes, downloadBytes, totalBytes } = props.usage ?? {}
  if (!isAmount(uploadBytes) || !isAmount(downloadBytes)) return undefined
  const used = prettyBytesHelper(uploadBytes + downloadBytes, { binary: true })
  if (!isAmount(totalBytes)) return used
  const total = prettyBytesHelper(totalBytes, { binary: true })
  return t('managedSubPreviewUsedOfTotal', { used, total })
})
const remaining = computed(() => {
  const { uploadBytes, downloadBytes, totalBytes } = props.usage ?? {}
  if (!isAmount(uploadBytes) || !isAmount(downloadBytes) || !isAmount(totalBytes)) return undefined
  return prettyBytesHelper(Math.max(0, totalBytes - uploadBytes - downloadBytes), { binary: true })
})
const metadataNote = computed(() => {
  if (!props.showUsage || (traffic.value && remaining.value && expiry.value)) return undefined
  if (props.usageRecorded || props.usage) return t('managedSubPreviewMetadataMissingAtSource')
  if (downloaded.value) return t('managedSubPreviewMetadataMissingInCache')
  if (downloadFailed.value) return t('managedSubPreviewMetadataReadFailed')
  return t('managedSubPreviewMetadataPending')
})
const issue = computed(() => {
  const issue = props.attempt?.issue
  if (!issue) return undefined
  const status = issue.status
  return {
    stage: t(Object.hasOwn(stages, issue.stage) ? stages[issue.stage] : stages.request),
    message: t(Object.hasOwn(messages, issue.code) ? messages[issue.code] : messages.request_failed),
    status: typeof status === 'number' && Number.isInteger(status) && status >= 100 && status <= 599
      ? status
      : undefined,
  }
})
</script>
