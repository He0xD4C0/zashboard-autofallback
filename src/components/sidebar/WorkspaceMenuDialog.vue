<template>
  <dialog
    ref="dialog"
    class="workspace-menu-dialog rounded-box border-base-300 bg-base-100 text-base-content border shadow-xl"
    :aria-label="t('shellAllPages')"
    @close="open = false"
    @click.self="open = false"
  >
    <div class="flex max-h-[inherit] flex-col">
      <header
        class="border-base-300 flex shrink-0 items-center justify-between gap-3 border-b px-4 py-2"
      >
        <h2 class="font-semibold">{{ t('shellAllPages') }}</h2>
        <button
          type="button"
          class="btn btn-circle btn-ghost min-h-11 min-w-11"
          :aria-label="t('close')"
          autofocus
          @click="open = false"
        >
          <XMarkIcon
            class="size-5"
            aria-hidden="true"
          />
        </button>
      </header>
      <WorkspaceNavigation
        class="min-h-0 overflow-y-auto overscroll-contain p-4"
        @navigate="open = false"
      />
    </div>
  </dialog>
</template>

<script setup lang="ts">
import { XMarkIcon } from '@heroicons/vue/24/outline'
import { useTemplateRef, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import WorkspaceNavigation from './WorkspaceNavigation.vue'

const { t } = useI18n()
const open = defineModel<boolean>({ required: true })
const dialog = useTemplateRef<HTMLDialogElement>('dialog')

watch(
  [open, dialog],
  ([shouldOpen, element]) => {
    if (!element || element.open === shouldOpen) return
    if (shouldOpen) element.showModal()
    else element.close()
  },
  { flush: 'post' },
)
</script>

<style scoped>
.workspace-menu-dialog {
  position: fixed;
  inset-block: auto max(0.5rem, env(safe-area-inset-bottom));
  inset-inline: 0;
  margin-inline: auto;
  inline-size: min(calc(100% - 1rem), 28rem);
  max-block-size: min(calc(100dvb - 1rem - env(safe-area-inset-bottom)), 36rem);
  padding: 0;
}

.workspace-menu-dialog::backdrop {
  background: oklch(0% 0 0 / 0.4);
}
</style>
