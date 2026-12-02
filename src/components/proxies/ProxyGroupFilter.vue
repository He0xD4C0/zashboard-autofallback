<template>
  <div
    class="relative flex items-center"
    @click.stop
    @focusout="handleFocusOut"
  >
    <button
      v-if="!showInput"
      ref="trigger"
      type="button"
      class="btn btn-circle btn-ghost btn-xs text-base-content/70 hover:text-base-content opacity-0 transition-opacity duration-200 group-hover:opacity-100 focus-visible:opacity-100 motion-reduce:transition-none [@media(any-pointer:coarse)]:opacity-100"
      :aria-label="t('search')"
      @click.stop="handlerShowInput"
    >
      <MagnifyingGlassIcon class="h-3.5 w-3.5" />
    </button>
    <div
      class="relative min-w-0 flex-1 overflow-hidden transition-[max-width,opacity] duration-200 ease-out motion-reduce:transition-none"
      :class="showInput ? 'max-w-32 opacity-100' : 'max-w-0 opacity-0'"
      :inert="!showInput"
    >
      <input
        ref="inputRef"
        v-model="keyword"
        type="text"
        class="border-base-300 h-7 w-full min-w-0 border-b text-xs outline-none"
        :placeholder="placeholder || `${t('search')} | Regex`"
        :aria-label="placeholder || t('search')"
        @keydown.escape.stop.prevent="handlerReset"
      />
      <button
        type="button"
        :aria-label="t('clear')"
        class="btn btn-ghost btn-circle btn-xs absolute top-1/2 right-0 h-5 min-h-5 w-5 -translate-y-1/2 p-0"
        @click.stop="handlerReset"
      >
        <XMarkIcon class="h-3 w-3" />
      </button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { proxyGroupFilterMap } from '@/store/settings'
import { MagnifyingGlassIcon, XMarkIcon } from '@heroicons/vue/24/outline'
import { computed, nextTick, ref } from 'vue'
import { useI18n } from 'vue-i18n'

const props = defineProps<{
  groupName: string
  placeholder?: string
}>()

const { t } = useI18n()
const inputRef = ref<HTMLInputElement | null>(null)
const trigger = ref<HTMLButtonElement>()
const keyword = computed({
  get: () => proxyGroupFilterMap.value[props.groupName] ?? '',
  set: (value: string) => {
    proxyGroupFilterMap.value[props.groupName] = value
  },
})
const showInput = ref(Boolean(keyword.value.trim()))

const handlerShowInput = async () => {
  showInput.value = true
  await nextTick()
  inputRef.value?.focus()
}

const handlerReset = async () => {
  keyword.value = ''
  delete proxyGroupFilterMap.value[props.groupName]
  showInput.value = false
  await nextTick()
  trigger.value?.focus()
}

function handleFocusOut(event: FocusEvent) {
  const next = event.relatedTarget
  if (next instanceof Node && (event.currentTarget as HTMLElement).contains(next)) return
  if (!keyword.value.trim()) showInput.value = false
}
</script>
