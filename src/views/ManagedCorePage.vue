<template>
  <main class="mx-auto w-full max-w-4xl min-w-0 space-y-5 p-5 pb-24 md:pb-5">
    <RouterLink
      v-if="route.query.returnTo && state?.status === 'running'"
      :to="setupDestination(route.query)"
      class="btn btn-ghost min-h-11"
    >
      {{ t('back') }}
    </RouterLink>
    <h1 class="text-2xl font-semibold">{{ t('managedCore') }}</h1>

    <p
      v-if="loading && !state && !readError"
      role="status"
    >
      {{ t('backendConnecting') }}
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
        @click="refreshCore"
      >
        {{ t('retry') }}
      </button>
    </div>

    <template v-if="state">
      <section class="rounded-box border-base-300 bg-base-100 border p-4">
        <dl class="grid grid-cols-[auto_1fr] gap-x-5 gap-y-1 text-sm">
          <dt>{{ t('managedCoreStatus') }}</dt>
          <dd>{{ t('managedCoreStatus_' + state.status) }}</dd>
          <dt>{{ t('managedCoreVersion') }}</dt>
          <dd>{{ state.current || '—' }}</dd>
          <dt>{{ t('managedCorePrevious') }}</dt>
          <dd>{{ state.previous || '—' }}</dd>
        </dl>
        <div class="mt-4 flex flex-wrap gap-2">
          <button
            type="button"
            class="btn min-h-12"
            :disabled="disabled || state.status === 'running'"
            @click="run('start')"
          >
            {{ t('managedCoreStart') }}
          </button>
          <button
            type="button"
            class="btn min-h-12"
            :disabled="disabled || state.status !== 'running'"
            @click="run('stop')"
          >
            {{ t('managedCoreStop') }}
          </button>
          <button
            type="button"
            class="btn min-h-12"
            :disabled="disabled || state.status !== 'running'"
            @click="run('restart')"
          >
            {{ t('restartCore') }}
          </button>
          <button
            type="button"
            class="btn min-h-12"
            :disabled="disabled || !state.previous"
            @click="run('rollback')"
          >
            {{ t('managedCoreRollback') }}
          </button>
        </div>
      </section>

      <form
        method="post"
        :action="managedCoreUrl.href"
        class="rounded-box border-base-300 bg-base-100 flex flex-wrap items-end gap-3 border p-4"
        @submit.prevent="run('upgrade')"
      >
        <div>
          <label
            for="mihomo-release"
            class="mb-1 block text-sm"
            >{{ t('managedCoreRelease') }}</label
          >
          <input
            id="mihomo-release"
            v-model.trim="version"
            name="version"
            class="input input-bordered min-h-12 text-base"
            placeholder="v1.19.33"
            pattern="v[0-9]+\.[0-9]+\.[0-9]+"
            autocapitalize="none"
            autocomplete="off"
            spellcheck="false"
            required
          />
        </div>
        <button
          type="submit"
          class="btn btn-primary min-h-12"
          :disabled="disabled"
        >
          {{ t('upgradeCore') }}
        </button>
      </form>
    </template>

    <p
      v-if="working === 'lifecycle'"
      class="text-sm"
      role="status"
    >
      {{ t('managedCoreWorking') }}
    </p>
    <p
      v-if="lifecycleError || state?.message"
      class="alert alert-error"
      role="alert"
    >
      {{ lifecycleError || state?.message }}
    </p>
  </main>
</template>

<script setup lang="ts">
import { submitManaged, useManagedCore } from '@/composables/use-managed-core'
import { managedCoreUrl, setupDestination } from '@/helper/managed-core'
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute } from 'vue-router'

type Lifecycle = 'start' | 'stop' | 'restart' | 'rollback' | 'upgrade'

const { t } = useI18n()
const route = useRoute()
const { state, loading, readError, lifecycleError, busy, working, refreshCore } = useManagedCore()
const disabled = computed(() => busy.value || !!readError.value)
const version = ref('')

function run(action: Lifecycle) {
  if (action !== 'start' && !window.confirm(t('managedCoreConfirm'))) return
  void submitManaged(
    'lifecycle',
    managedCoreUrl,
    action === 'upgrade' ? { action, version: version.value } : { action },
  )
}
</script>
