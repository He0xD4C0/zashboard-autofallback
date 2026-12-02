<template>
  <section class="space-y-3" aria-labelledby="managed-local-rules-title">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <h2 id="managed-local-rules-title" class="font-semibold">{{ t('managedLocalRules') }}</h2>
      <button type="button" class="btn btn-sm" :disabled="disabled || !!draft || rules.length >= 100" @click="edit()">
        {{ t('managedAddRule') }}
      </button>
    </div>
    <p class="text-sm opacity-70">{{ t('managedLocalRuleOrder') }}</p>
    <p v-if="!rules.length" class="text-sm opacity-70">{{ t('noData') }}</p>

    <ol v-else class="divide-y divide-base-300">
      <li v-for="(rule, index) in rules" :key="index" class="flex flex-wrap items-center gap-2 py-2">
        <code class="min-w-40 flex-1 break-all text-sm">{{ rule }}</code>
        <button type="button" class="btn btn-ghost btn-xs" :disabled="disabled || !!draft || index === 0"
          :aria-label="t('managedMoveUp', { name: rule })" @click="move(index, index - 1)">↑</button>
        <button type="button" class="btn btn-ghost btn-xs" :disabled="disabled || !!draft || index === rules.length - 1"
          :aria-label="t('managedMoveDown', { name: rule })" @click="move(index, index + 1)">↓</button>
        <button type="button" class="btn btn-xs" :disabled="disabled || !!draft" @click="edit(index)">
          {{ t('managedEditRule') }}
        </button>
        <button type="button" class="btn btn-ghost btn-xs text-error" :disabled="disabled || !!draft" @click="remove(index)">
          {{ t('delete') }}
        </button>
      </li>
    </ol>

    <form v-if="draft" class="flex flex-wrap items-end gap-2" @submit.prevent="save">
      <div class="min-w-40 flex-1 space-y-1">
        <label :for="inputId" class="block text-sm">{{ t(draft.index === rules.length ? 'managedAddRule' : 'managedEditRule') }}</label>
        <p :id="inputId + '-hint'" class="text-sm">{{ t('managedRuleTargetHint', { targets: ruleTargets.join(' / ') }) }}</p>
        <input :id="inputId" ref="ruleInput" v-model.trim="draft.rule" class="input input-bordered w-full font-mono"
          name="rule" placeholder="DOMAIN-SUFFIX,example.com,DIRECT" autocomplete="off" spellcheck="false"
          :aria-describedby="inputId + '-hint' + (showTargetError ? ' ' + inputId + '-error' : '')"
          :aria-invalid="showTargetError" maxlength="2048" required @blur="checked = true" @invalid="checked = true" />
        <p v-if="showTargetError" :id="inputId + '-error'" class="text-error text-sm">{{ t('managedRuleUnsupportedTarget', { target }) }}</p>
      </div>
      <button type="submit" class="btn btn-sm" :disabled="disabled || !!draftChanged">{{ t('save') }}</button>
      <button type="button" class="btn btn-ghost btn-sm" @click="draft = null">{{ t('cancel') }}</button>
      <p v-if="draftChanged" class="basis-full text-sm text-error" role="status">{{ t('managedRuleChanged') }}</p>
    </form>
    <details v-if="unappliedRules.length" class="space-y-2 text-sm">
      <summary>{{ t('managedUnappliedRules') }}</summary>
      <ul class="list-inside list-disc space-y-1">
        <li v-for="(rule, index) in unappliedRules" :key="index"><code class="break-all">{{ rule }}</code></li>
      </ul>
    </details>
  </section>
</template>

<script setup lang="ts">
import { ruleTargets } from '@/types/managed-panel'
import { computed, ref, useId, useTemplateRef, watchEffect } from 'vue'
import { useI18n } from 'vue-i18n'

const props = defineProps<{
  rules: string[]
  unappliedRules: string[]
  disabled: boolean
  mutate: (rules: string[]) => Promise<boolean>
}>()
const { t } = useI18n()
const draft = ref<{ index: number; rule: string; previous: string | undefined } | null>(null)
const draftChanged = computed(() => draft.value && props.rules[draft.value.index] !== draft.value.previous)
const inputId = useId()
const ruleInput = useTemplateRef<HTMLInputElement>('ruleInput')
const checked = ref(false)
const target = computed(() => draft.value?.rule.split(',')[2]?.trim() || '')
const invalidTarget = computed(() => !!target.value && !ruleTargets.some((value) => value === target.value))
const showTargetError = computed(() => invalidTarget.value &&
  (checked.value || !ruleTargets.some((value) => value.startsWith(target.value))))
watchEffect(() => {
  ruleInput.value?.setCustomValidity(invalidTarget.value ? t('managedRuleUnsupportedTarget', { target: target.value }) : '')
}, { flush: 'sync' })

function edit(index = props.rules.length) {
  const previous = props.rules[index]
  checked.value = false
  draft.value = { index, rule: previous ?? '', previous }
}

async function save() {
  const current = draft.value
  if (!current?.rule || draftChanged.value || invalidTarget.value) return
  const rules = [...props.rules]
  rules[current.index] = current.rule
  if (await props.mutate(rules) && draft.value === current) draft.value = null
}

function move(from: number, to: number) {
  const rules = [...props.rules]
  const [rule] = rules.splice(from, 1)
  rules.splice(to, 0, rule)
  void props.mutate(rules)
}

function remove(index: number) {
  if (!window.confirm(t('managedConfirmRemove', { name: props.rules[index] }))) return
  void props.mutate(props.rules.filter((_, position) => position !== index))
}
</script>
