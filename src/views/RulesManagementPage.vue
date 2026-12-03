<template>
  <main class="mx-auto w-full max-w-4xl min-w-0 space-y-5 p-5 pb-24 md:pb-5">
    <h1 class="text-2xl font-semibold">{{ t('rulesManagement') }}</h1>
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
    <template v-if="source">
      <p
        v-if="source.source"
        class="text-sm break-all"
      >
        {{ t('managedRulesCurrent') }} {{ source.source }}
        <code
          v-if="source.officialRevision"
          :title="source.officialRevision"
        >
          {{ source.officialRevision.slice(0, 12) }}
        </code>
      </p>
      <ManagedSourceGroups
        kind="rules"
        :groups="source.groups"
        :disabled="disabled"
        :mutate="mutate"
      />
      <ManagedLocalRules
        :rules="source.localRules"
        :conflicts="source.localConflicts ?? []"
        :revision="source.revision"
        :unapplied-rules="source.unappliedLocalRules ?? []"
        :disabled="disabled"
        :mutate="saveLocalRules"
      />
    </template>
  </main>
</template>

<script setup lang="ts">
import ManagedDraftStatus from '@/components/managed/ManagedDraftStatus.vue'
import ManagedLocalRules from '@/components/managed/ManagedLocalRules.vue'
import ManagedSourceGroups from '@/components/managed/ManagedSourceGroups.vue'
import { useManagedSourceDraft } from '@/composables/use-managed-source-draft'
import { useI18n } from 'vue-i18n'

defineOptions({ name: 'RulesManagementPage' })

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
} = useManagedSourceDraft('rules')

function retry() {
  void refreshCore()
  void reload()
}

function saveLocalRules(entries: string[]) {
  return mutate({ action: 'local-rules', rules: entries })
}
</script>
