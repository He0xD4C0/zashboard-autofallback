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
        <span class="text-sm tabular-nums">{{ index + 1 }}</span>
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
        <ManagedRuleConflicts class="basis-full" :conflicts="conflictsByRow.get(index + 1) ?? []" />
      </li>
    </ol>

    <form v-if="draft" class="flex flex-wrap items-end gap-2" @submit.prevent="save">
      <div class="min-w-40 flex-1 space-y-1">
        <label :for="inputId" class="block text-sm">{{ t(draft.index === rules.length ? 'managedAddRule' : 'managedEditRule') }}</label>
        <p :id="inputId + '-hint'" class="text-sm">{{ t('managedRuleTargetHint', { targets: ruleTargets.join(' / ') }) }}</p>
        <input :id="inputId" ref="ruleInput" v-model.trim="draft.rule" class="input input-bordered w-full font-mono"
          name="rule" placeholder="DOMAIN-SUFFIX,example.com,DIRECT" autocomplete="off" spellcheck="false"
          :aria-describedby="inputId + '-hint' + (showError ? ' ' + inputId + '-error' : '')"
          :aria-invalid="showError" maxlength="2048" required @blur="checked = true" @invalid="checked = true" />
        <p v-if="showError" :id="inputId + '-error'" class="text-error text-sm" role="status">{{ fieldError }}</p>
        <p v-if="validationError" class="text-error text-sm" role="status">{{ validationError }}</p>
        <ManagedRuleConflicts :conflicts="validation?.valid ? validation.conflicts : []" />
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
import { managedCoreUrl } from '@/helper/managed-core'
import { managedErrorMessage, requestManaged } from '@/composables/use-managed-core'
import ManagedRuleConflicts from './ManagedRuleConflicts.vue'
import type { LocalRuleConflict, LocalRuleValidation } from '@/types/managed-panel'
import { ruleTargets } from '@/types/managed-panel'
import { computed, ref, useId, useTemplateRef, watch, watchEffect } from 'vue'
import { useI18n } from 'vue-i18n'

const props = defineProps<{
  rules: string[]
  conflicts: LocalRuleConflict[]
  revision: number
  unappliedRules: string[]
  disabled: boolean
  mutate: (rules: string[]) => Promise<boolean>
}>()
const { t } = useI18n()
const draft = ref<{ index: number; rule: string; previous: string | undefined; revision: number } | null>(null)
const draftChanged = computed(() => draft.value && (props.revision !== draft.value.revision || props.rules[draft.value.index] !== draft.value.previous))
const inputId = useId()
const ruleInput = useTemplateRef<HTMLInputElement>('ruleInput')
const checked = ref(false)
const target = computed(() => draft.value?.rule.split(',')[2]?.trim() || '')
const invalidTarget = computed(() => !!target.value && !ruleTargets.some((value) => value === target.value))
const validation = ref<LocalRuleValidation>()
const validationError = ref('')
const fieldError = computed(() => {
  if (invalidTarget.value) return t('managedRuleUnsupportedTarget', { target: target.value })
  if (validation.value?.valid === false) return t('managedRuleError_' + validation.value.error)
  return ''
})
const showError = computed(() => Boolean(fieldError.value) &&
  (checked.value || (invalidTarget.value && !ruleTargets.some((value) => value.startsWith(target.value)))))
const conflictsByRow = computed(() => {
  const result = new Map<number, LocalRuleConflict[]>()
  for (const pair of props.conflicts) {
    for (const row of [pair.first, pair.second]) {
      if (!result.has(row)) result.set(row, [])
      result.get(row)?.push(pair)
    }
  }
  return result
})
const validationUrl = new URL('rules', managedCoreUrl)
let validationRequest: Promise<LocalRuleValidation> | undefined

function validate(index: number, rule: string, revision: number) {
  return requestManaged<LocalRuleValidation>(validationUrl, { action: 'validate-local-rule', index, rule, revision })
}

watch([() => draft.value?.rule, () => draft.value?.index, () => draft.value?.revision], ([rule, index, revision], _, onCleanup) => {
  validation.value = undefined
  validationError.value = ''
  validationRequest = undefined
  if (!rule || index === undefined || revision === undefined || invalidTarget.value) return
  let current = true
  const timer = window.setTimeout(() => {
    validationRequest = validate(index, rule, revision)
    void validationRequest.then(
      result => { if (current) validation.value = result },
      cause => { if (current) validationError.value = managedErrorMessage(cause) },
    )
  }, 250)
  onCleanup(() => {
    current = false
    window.clearTimeout(timer)
  })
}, { flush: 'sync' })

watchEffect(() => {
  ruleInput.value?.setCustomValidity(fieldError.value)
}, { flush: 'sync' })

function edit(index = props.rules.length) {
  const previous = props.rules[index]
  checked.value = false
  draft.value = { index, rule: previous ?? '', previous, revision: props.revision }
}

let saving = false
async function save() {
  checked.value = true
  const current = draft.value
  if (saving || !current?.rule || draftChanged.value || invalidTarget.value) return
  const rule = current.rule
  saving = true
  validationError.value = ''
  try {
    const result = validation.value ?? await validationRequest
      ?? await validate(current.index, rule, current.revision)
    if (draft.value !== current || current.rule !== rule || draftChanged.value) return
    validation.value = result
    if (!result.valid) return
    const rules = [...props.rules]
    rules[current.index] = rule
    if (await props.mutate(rules) && draft.value === current) draft.value = null
  } catch (cause) {
    if (draft.value === current && current.rule === rule) {
      validationRequest = undefined
      validationError.value = managedErrorMessage(cause)
    }
  } finally {
    saving = false
  }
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
