<template>
  <div class="space-y-3">
    <div
      v-if="state?.activeRevision !== undefined"
      class="rounded-box border-base-300 bg-base-100 flex flex-wrap items-center justify-between gap-3 border p-4"
    >
      <div class="space-y-1 text-sm">
        <p>{{ t('managedActiveRevision', { revision: state.activeRevision }) }}</p>
        <p v-if="state.pending">{{ t('managedDraftRevision', { revision: state.revision }) }}</p>
        <p
          v-if="state.pending"
          role="status"
        >
          {{ t('managedRoutingDraftPending') }}
        </p>
      </div>
      <button
        type="button"
        class="btn btn-primary min-h-12"
        :disabled="!canApply"
        @click="emit('apply')"
      >
        {{ t(state.pending ? 'apply' : 'refresh') }}
      </button>
    </div>
    <p
      v-if="working"
      class="text-sm"
      role="status"
    >
      {{ t('managedCoreWorking') }}
    </p>
    <p
      v-if="error"
      class="alert alert-error"
      role="alert"
    >
      {{ error }}
    </p>
    <div
      v-if="readError"
      class="alert alert-error flex flex-wrap"
    >
      <span role="alert">{{ readError }}</span>
      <button
        type="button"
        class="btn min-h-11"
        :disabled="loading"
        @click="emit('retry')"
      >
        {{ t('retry') }}
      </button>
    </div>
    <p
      v-else-if="!state"
      class="text-sm"
      role="status"
    >
      {{ t('backendConnecting') }}
    </p>
  </div>
</template>

<script setup lang="ts">
import type { ManagedRevision } from '@/types/managed-panel'
import { useI18n } from 'vue-i18n'

defineProps<{
  state?: Partial<ManagedRevision>
  canApply: boolean
  loading: boolean
  working: boolean
  readError: string
  error: string
}>()
const emit = defineEmits<{ apply: []; retry: [] }>()
const { t } = useI18n()
</script>
