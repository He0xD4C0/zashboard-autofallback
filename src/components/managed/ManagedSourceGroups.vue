<template>
  <section class="space-y-3" :aria-labelledby="`managed-${kind}-title`">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <h2 :id="`managed-${kind}-title`" :class="isRules ? 'font-semibold' : 'sr-only'">
        {{ t(isRules ? 'managedRules' : 'managedSubscriptions') }}
      </h2>
      <button type="button" class="btn btn-sm" :disabled="disabled" @click="editGroup()">
        {{ t('managedAddGroup') }}
      </button>
    </div>
    <p v-if="!orderedGroups.length" class="text-sm opacity-70">{{ t('noData') }}</p>

    <form v-if="groupDraft" class="flex flex-wrap items-end gap-2"
      @submit.prevent="saveGroup">
      <label class="form-control flex-1">
        <span class="mb-1 text-sm">{{ t('name') }}</span>
        <input ref="groupName" v-model.trim="groupDraft.name" class="input input-bordered w-full" required maxlength="80" />
      </label>
      <label v-if="isRules" class="form-control">
        <span class="mb-1 text-sm">{{ t('managedRuleTarget') }}</span>
        <select v-model="groupDraft.target" class="select select-bordered" :aria-label="t('managedRuleTarget')">
          <option value="DIRECT">DIRECT</option>
          <option value="出口">出口</option>
        </select>
      </label>
      <label class="flex items-center gap-2 text-sm">
        <input v-model="groupDraft.enabled" type="checkbox" class="checkbox checkbox-sm" />
        {{ t('managedSubscriptionEnabled') }}
      </label>
      <button type="submit" class="btn btn-sm" :disabled="disabled">{{ t('save') }}</button>
      <button type="button" class="btn btn-ghost btn-sm" @click="groupDraft = null">{{ t('cancel') }}</button>
    </form>

    <article v-for="(group, groupIndex) in orderedGroups" :key="group.id"
      class="space-y-3 rounded-box border border-base-300 p-3" :aria-label="group.name">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="min-w-0">
          <h3 class="break-words font-medium">{{ group.name }}</h3>
          <p class="text-xs opacity-70">
            {{ t(group.enabled ? 'managedSubscriptionEnabled' : 'managedSubscriptionDisabled') }}
            <span v-if="isRules && group.target"> · {{ group.target }}</span>
          </p>
        </div>
        <div class="flex flex-wrap gap-1">
          <button type="button" class="btn btn-ghost btn-sm" :disabled="disabled || groupIndex === 0"
            :aria-label="t('managedMoveUp', { name: group.name })"
            @click="mutate({ action: 'move-group', id: group.id, position: groupIndex - 1 })">↑</button>
          <button type="button" class="btn btn-ghost btn-sm"
            :disabled="disabled || groupIndex === orderedGroups.length - 1"
            :aria-label="t('managedMoveDown', { name: group.name })"
            @click="mutate({ action: 'move-group', id: group.id, position: groupIndex + 1 })">↓</button>
          <button type="button" class="btn btn-sm" :disabled="disabled" @click="editGroup(group)">
            {{ t('managedEditGroup') }}
          </button>
          <button type="button" class="btn btn-ghost btn-sm text-error" :disabled="disabled"
            @click="deleteGroup(group)">{{ t('delete') }}</button>
        </div>
      </div>

      <ul v-if="group.sources.length" class="divide-y divide-base-300">
        <li v-for="(source, sourceIndex) in group.sources" :key="source.id"
          class="flex flex-wrap items-center justify-between gap-2 py-2">
          <div class="min-w-0 space-y-1">
            <p class="break-words text-sm font-medium">{{ source.name }}</p>
            <p class="break-all text-xs opacity-70">
              {{ source.host }} · {{ t(source.enabled ? 'managedSubscriptionEnabled' : 'managedSubscriptionDisabled') }}
              <span v-if="source.cached"> · {{ t(isRules ? 'managedSourceCached' : 'managedSubPreviewDownloadCache') }}</span>
              <span v-if="source.behavior && source.format"> · {{ source.behavior }} / {{ source.format }}</span>
            </p>
            <ManagedSubscriptionDetails
              v-if="!isRules"
              :usage="source.subscriptionMetadata?.usage"
              :usage-recorded="source.subscriptionMetadata?.usageRecorded"
              :downloaded-at="source.subscriptionMetadata?.lastSuccessAt"
              :last-preview="source.subscriptionMetadata?.lastPreview"
              :attempt="source.subscriptionMetadata?.lastAttempt"
              show-usage
            />
            <p v-if="source.lastError" class="break-all text-xs text-error">
              {{ isRules ? source.lastError : t('managedSubPreviewRefreshFailed') }}
            </p>
          </div>
          <div class="flex flex-wrap gap-1">
            <button type="button" class="btn btn-ghost btn-xs" :disabled="disabled || sourceIndex === 0"
              :aria-label="t('managedMoveUp', { name: source.name })"
              @click="moveSource(group, source, sourceIndex - 1)">↑</button>
            <button type="button" class="btn btn-ghost btn-xs"
              :disabled="disabled || sourceIndex === group.sources.length - 1"
              :aria-label="t('managedMoveDown', { name: source.name })"
              @click="moveSource(group, source, sourceIndex + 1)">↓</button>
            <button v-if="!isRules" type="button" class="btn btn-xs" :disabled="disabled"
              :aria-disabled="previewBusy || undefined"
              @click="!previewBusy && emit('preview', { action: 'preview', groupId: group.id, id: source.id, name: source.name })">
              {{ t('managedSubscriptionTestNodes') }}
            </button>
            <button type="button" class="btn btn-xs" :disabled="disabled" @click="editSource(group, source)">
              {{ t('managedEditSource') }}
            </button>
            <select v-if="orderedGroups.length > 1" class="select select-bordered select-xs"
              :aria-label="t('managedMoveSourceTo')" :disabled="disabled" value=""
              @change="moveToGroup($event, group, source)">
              <option value="" disabled>{{ t('managedMoveSourceTo') }}</option>
              <option v-for="destination in orderedGroups.filter((row) => row.id !== group.id)"
                :key="destination.id" :value="destination.id">{{ destination.name }}</option>
            </select>
            <button type="button" class="btn btn-ghost btn-xs text-error" :disabled="disabled"
              @click="deleteSource(group, source)">{{ t('delete') }}</button>
          </div>
        </li>
      </ul>
      <button type="button" class="btn btn-sm" :disabled="disabled" @click="editSource(group)">
        {{ t('managedAddSource') }}
      </button>
      <form v-if="sourceDraft?.groupId === group.id" class="flex flex-wrap items-end gap-2"
        @submit.prevent="saveSource">
        <label class="form-control">
          <span class="mb-1 text-sm">{{ t('name') }}</span>
          <input v-model.trim="sourceDraft.name" class="input input-bordered" maxlength="80" required />
        </label>
        <label class="form-control min-w-40 flex-1">
          <span class="mb-1 text-sm">{{ t(sourceDraft.id ? 'managedReplacementUrl' : isRules ? 'managedRuleProviderUrl' : 'managedSubscriptionUrl') }}</span>
          <input v-model.trim="sourceDraft.url" class="input input-bordered w-full" type="url" autocomplete="off"
            :maxlength="isRules ? 1024 : 2048" :required="!sourceDraft.id" />
        </label>
        <template v-if="isRules">
          <label class="form-control">
            <span class="mb-1 text-sm">{{ t('managedRuleBehavior') }}</span>
            <select v-model="sourceDraft.behavior" class="select select-bordered" :aria-label="t('managedRuleBehavior')">
              <option value="domain">domain</option>
              <option value="ipcidr">ipcidr</option>
            </select>
          </label>
          <label class="form-control">
            <span class="mb-1 text-sm">{{ t('managedRuleFormat') }}</span>
            <select v-model="sourceDraft.format" class="select select-bordered" :aria-label="t('managedRuleFormat')">
              <option value="mrs">mrs</option>
              <option value="yaml">yaml</option>
              <option value="text">text</option>
            </select>
          </label>
        </template>
        <label class="flex items-center gap-2 text-sm">
          <input v-model="sourceDraft.enabled" type="checkbox" class="checkbox checkbox-sm" />
          {{ t('managedSubscriptionEnabled') }}
        </label>
        <button v-if="!isRules" type="button" class="btn btn-ghost btn-sm" :disabled="disabled"
          :aria-disabled="previewBusy || undefined"
          @click="previewDraft">{{ t('managedSubscriptionPreviewLink') }}</button>
        <button type="submit" class="btn btn-sm" :disabled="disabled">{{ t('save') }}</button>
        <button type="button" class="btn btn-ghost btn-sm" @click="sourceDraft = null">{{ t('cancel') }}</button>
      </form>
    </article>
  </section>
</template>

<script setup lang="ts">
import { copySorted } from '@/helper/array'
import ManagedSubscriptionDetails from '@/components/managed/ManagedSubscriptionDetails.vue'
import type {
  ManagedPreview,
  ManagedSource,
  ManagedSourceChange,
  ManagedSourceGroup,
  ManagedSourceKind,
  RuleBehavior,
  RuleFormat,
  RuleTarget,
} from '@/types/managed-panel'
import { computed, nextTick, ref } from 'vue'
import { useI18n } from 'vue-i18n'

const props = defineProps<{
  kind: ManagedSourceKind
  groups: ManagedSourceGroup[]
  disabled: boolean
  previewBusy?: boolean
  mutate: (change: ManagedSourceChange) => Promise<boolean>
}>()
const emit = defineEmits<{ preview: [request: ManagedPreview] }>()
const { t } = useI18n()
const isRules = computed(() => props.kind === 'rules')
const orderedGroups = computed(() => copySorted(props.groups, (a, b) => a.position - b.position).map((group) => ({
  ...group,
  sources: copySorted(group.sources, (a, b) => a.position - b.position),
})))
const groupDraft = ref<{ id?: string; name: string; enabled: boolean; target: RuleTarget } | null>(null)
const groupName = ref<HTMLInputElement>()
const sourceDraft = ref<{
  groupId: string
  id?: string
  name: string
  enabled: boolean
  url: string
  behavior: RuleBehavior
  format: RuleFormat
} | null>(null)

function editGroup(group?: ManagedSourceGroup) {
  if (groupDraft.value?.id === group?.id && groupDraft.value) return
  groupDraft.value = { id: group?.id, name: group?.name ?? '', enabled: group?.enabled ?? true, target: group?.target ?? 'DIRECT' }
  void nextTick(() => groupName.value?.focus())
}

async function saveGroup() {
  const draft = groupDraft.value
  if (!draft || !draft.name) return
  const { id, name, enabled, target } = draft
  if (await props.mutate({ action: 'save-group', id, name, enabled, ...(isRules.value && { target }) })) {
    if (groupDraft.value === draft) groupDraft.value = null
  }
}

function deleteGroup(group: ManagedSourceGroup) {
  if (window.confirm(t('managedConfirmRemove', { name: group.name }))) {
    void props.mutate({ action: 'delete-group', id: group.id })
  }
}

function editSource(group: ManagedSourceGroup, source?: ManagedSource) {
  sourceDraft.value = {
    groupId: group.id, id: source?.id, name: source?.name ?? '', enabled: source?.enabled ?? true,
    behavior: source?.behavior ?? 'domain', format: source?.format ?? 'mrs', url: '',
  }
}

async function saveSource() {
  const draft = sourceDraft.value
  if (!draft || !draft.name || (!draft.id && !draft.url)) return
  const { groupId, id, name, enabled, url, behavior, format } = draft
  if (await props.mutate({
    action: 'save-source', groupId, id, name, enabled,
    ...(url && { url }), ...(isRules.value && { behavior, format }),
  })) {
    if (sourceDraft.value === draft) sourceDraft.value = null
  }
}

function deleteSource(group: ManagedSourceGroup, source: ManagedSource) {
  if (window.confirm(t('managedConfirmRemove', { name: source.name }))) {
    void props.mutate({ action: 'delete-source', groupId: group.id, id: source.id })
  }
}

function moveSource(group: ManagedSourceGroup, source: ManagedSource, position: number) {
  void props.mutate({ action: 'move-source', groupId: group.id, id: source.id, position })
}

function moveToGroup(event: Event, group: ManagedSourceGroup, source: ManagedSource) {
  const input = event.currentTarget as HTMLSelectElement
  const destination = props.groups.find((candidate) => candidate.id === input.value)
  input.value = ''
  if (destination && destination.id !== group.id) {
    void props.mutate({ action: 'move-source', groupId: group.id, id: source.id,
      toGroupId: destination.id, position: destination.sources.length })
  }
}

function previewDraft(event: MouseEvent) {
  if (props.previewBusy) return
  const draft = sourceDraft.value
  if (!draft || !(event.currentTarget as HTMLButtonElement).form?.reportValidity()) return
  const { groupId, id, name, url } = draft
  if (name && (id || url)) emit('preview', { action: 'preview', groupId, id, name, ...(url && { url }) })
}
</script>
