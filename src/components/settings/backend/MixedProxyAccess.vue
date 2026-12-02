<template>
  <div
    class="space-y-2"
    @command.capture="copyCommand"
  >
    <p class="text-sm">
      {{ t('mixedProxyClientAccess') }}
      <code class="ml-1 font-medium wrap-anywhere">{{ endpoint }}</code>
    </p>
    <div class="grid gap-2 sm:grid-cols-2">
      <div
        v-for="scheme in schemes"
        :key="scheme.protocol"
        class="min-w-0 space-y-1"
      >
        <label
          :for="`${fieldId}-${scheme.protocol}`"
          class="text-xs"
          >{{ scheme.label }}</label
        >
        <div class="flex flex-wrap items-center gap-2">
          <input
            :id="`${fieldId}-${scheme.protocol}`"
            type="text"
            readonly
            :value="`${scheme.protocol}://${endpoint}`"
            class="input min-h-11 min-w-0 grow basis-48 font-mono text-sm"
          />
          <button
            type="button"
            class="btn btn-sm min-h-11"
            command="--copy"
            :commandfor="`${fieldId}-${scheme.protocol}`"
            @click="copyFallback"
          >
            {{ t('mixedProxyCopy', { protocol: scheme.label }) }}
          </button>
        </div>
      </div>
    </div>
    <p
      role="status"
      class="text-base-content/75 text-xs"
    >
      {{ feedback }}
    </p>
  </div>
</template>

<script setup lang="ts">
import { useTimeoutFn } from '@vueuse/core'
import { computed, ref, useId } from 'vue'
import { useI18n } from 'vue-i18n'

const props = defineProps<{ address: string; port: number }>()
const { t } = useI18n()
const fieldId = useId()
const endpoint = computed(() => {
  const host = props.address.includes(':') ? `[${props.address}]` : props.address
  return `${host}:${props.port}`
})
const schemes = [
  { protocol: 'http', label: 'HTTP' },
  { protocol: 'socks5', label: 'SOCKS5' },
]

const feedback = ref('')
const { start: clearFeedback } = useTimeoutFn(
  () => {
    feedback.value = ''
  },
  3000,
  { immediate: false },
)

async function copy(field: HTMLInputElement) {
  let copied = false
  try {
    await navigator.clipboard.writeText(field.value)
    copied = true
  } catch {
    const focused = document.activeElement
    field.focus({ preventScroll: true })
    field.select()
    try {
      copied = document.execCommand('copy')
    } catch {
      // Keep the read-only value selected so it can be copied manually.
    }
    if (copied && focused instanceof HTMLElement) focused.focus({ preventScroll: true })
  }
  feedback.value = t(copied ? 'copySuccess' : 'mixedProxyCopyFailed')
  clearFeedback()
}

function copyCommand(event: CommandEvent) {
  if (event.command === '--copy' && event.target instanceof HTMLInputElement)
    void copy(event.target)
}

function copyFallback(event: MouseEvent) {
  if ('CommandEvent' in window) return
  const button = event.currentTarget as HTMLButtonElement
  const field = document.getElementById(button.getAttribute('commandfor') ?? '')
  if (field instanceof HTMLInputElement) void copy(field)
}
</script>
