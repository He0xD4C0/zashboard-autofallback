<template>
  <Teleport to="#app-content">
    <Transition
      name="modal"
      :duration="350"
      @after-leave="onAfterLeave"
    >
      <dialog
        v-show="isOpen"
        ref="dialog"
        class="modal"
        :style="backdropSwipeStyle"
        :aria-labelledby="title ? titleId : undefined"
        @cancel.prevent="close"
        @close="!dialog?.open && close()"
      >
        <div
          class="modal-backdrop w-full"
          aria-hidden="true"
          @click="close"
        />

        <div
          ref="modalBoxRef"
          class="modal-box dialog-box bg-base-100 relative flex flex-col overflow-hidden p-0 outline-none"
          :class="boxClass"
          :style="boxSwipeStyle"
          tabindex="-1"
          @click.stop
          @keydown.enter.self="enter"
          @touchstart="onTouchStart"
          @touchmove="onTouchMove"
          @touchend="onTouchEnd"
          @touchcancel="onTouchCancel"
          @transitionend.self="onBoxTransitionEnd"
        >
          <header
            v-if="title && isOpen"
            class="dialog-header"
          >
            <h2
              :id="titleId"
              class="dialog-title font-semibold"
            >
              {{ title }}
            </h2>
            <div class="dialog-actions">
              <slot name="title-right" />
              <button
                type="button"
                class="btn btn-circle btn-ghost btn-sm dialog-close"
                :aria-label="$t('close')"
                @click="close"
              >
                <XMarkIcon class="size-5" />
              </button>
            </div>
          </header>
          <div
            v-if="isOpen"
            class="dialog-content"
            :class="{ 'dialog-content-flush': noPadding }"
          >
            <slot />
          </div>
        </div>
      </dialog>
    </Transition>
  </Teleport>
</template>

<script setup lang="ts">
import { useDialogOpenState } from '@/composables/use-dialog-state'
import { XMarkIcon } from '@heroicons/vue/24/outline'
import { computed, onBeforeUnmount, ref, useId, useTemplateRef, watch, type CSSProperties } from 'vue'

const MOBILE_MEDIA_QUERY = '(width < 48rem)'
const DIRECTION_LOCK_DISTANCE = 10
const VERTICAL_DOMINANCE_RATIO = 1.2
const MIN_FLING_DISTANCE = 48
const CLOSE_VELOCITY = 0.5
const SWIPE_TRANSITION = 'transform 0.35s cubic-bezier(0.32, 0.72, 0, 1), opacity 0.25s ease-out'
const SETTLE_TIMEOUT = 450

type SwipeState = 'idle' | 'pending' | 'dragging' | 'settling' | 'dismissing' | 'rejected'

const isOpen = defineModel<boolean>()
const titleId = useId()
defineProps<{
  noPadding?: boolean
  boxClass?: string
  title?: string
}>()
const emits = defineEmits<{
  (e: 'enter'): void
}>()

const modalBoxRef = ref<HTMLDivElement | undefined>(undefined)
const swipeState = ref<SwipeState>('idle')
const swipeOffset = ref(0)
const swipeAnimating = ref(false)

let startX = 0
let startY = 0
let startTime = 0
let endY = 0
let settleTimer: ReturnType<typeof setTimeout> | undefined

const swipeProgress = computed(() => {
  const height = modalBoxRef.value?.offsetHeight || 1
  return Math.min(swipeOffset.value / height, 1)
})

const boxSwipeStyle = computed<CSSProperties | undefined>(() => {
  if (
    swipeState.value !== 'dragging' &&
    swipeState.value !== 'settling' &&
    swipeState.value !== 'dismissing'
  )
    return

  return {
    transform: `translate3d(0, ${swipeOffset.value}px, 0)`,
    transition: swipeAnimating.value ? SWIPE_TRANSITION : 'none',
    willChange: 'transform',
  }
})

const backdropSwipeStyle = computed<CSSProperties | undefined>(() => {
  if (
    swipeState.value !== 'dragging' &&
    swipeState.value !== 'settling' &&
    swipeState.value !== 'dismissing'
  )
    return

  return {
    backgroundColor: `oklch(0% 0 0 / ${0.4 * (1 - swipeProgress.value)})`,
    transition: swipeAnimating.value ? 'background-color 0.25s ease-out' : 'none',
  }
})

useDialogOpenState(isOpen)

const dialog = useTemplateRef<HTMLDialogElement>('dialog')

const onAfterLeave = () => {
  if (!isOpen.value) dialog.value?.close()
  resetSwipe()
}

watch(
  [isOpen, dialog],
  ([open, element]) => {
    if (open && element) {
      resetSwipe()
      if (!element.open) {
        element.showModal()
        requestAnimationFrame(() => {
          if (isOpen.value && element.open && !element.contains(document.activeElement)) {
            const first = element.querySelector<HTMLElement>('[autofocus]') ??
              element.querySelector<HTMLButtonElement>('.dialog-close') ?? modalBoxRef.value
            first?.focus({ preventScroll: true })
          }
        })
      }
    } else if (swipeState.value !== 'dismissing') {
      resetSwipe()
    }
  },
  { flush: 'post' },
)

onBeforeUnmount(() => {
  dialog.value?.close()
  resetSwipe()
})

function isAtTopOfScrollableAncestors(target: EventTarget | null) {
  const modalBox = modalBoxRef.value
  let element = target instanceof Element ? target : null

  while (element && element !== modalBox) {
    if (element instanceof HTMLElement) {
      const { overflowY } = getComputedStyle(element)
      const isScrollable =
        (overflowY === 'auto' || overflowY === 'scroll') &&
        element.scrollHeight > element.clientHeight

      if (isScrollable && element.scrollTop > 0) return false
    }
    element = element.parentElement
  }

  return true
}

function onTouchStart(event: TouchEvent) {
  if (swipeState.value === 'dragging') {
    settleSwipe()
    return
  }
  if (swipeState.value === 'settling') resetSwipe()
  if (swipeState.value !== 'idle') return

  if (
    !isOpen.value ||
    !window.matchMedia(MOBILE_MEDIA_QUERY).matches ||
    event.touches.length !== 1
  ) {
    swipeState.value = 'rejected'
    return
  }

  const touch = event.touches[0]
  startX = touch.clientX
  startY = touch.clientY
  endY = startY
  startTime = performance.now()
  swipeState.value = isAtTopOfScrollableAncestors(event.target) ? 'pending' : 'rejected'
}

function onTouchMove(event: TouchEvent) {
  if (swipeState.value !== 'pending' && swipeState.value !== 'dragging') return
  if (event.touches.length !== 1) {
    onTouchCancel()
    return
  }

  const touch = event.touches[0]
  const deltaX = touch.clientX - startX
  const deltaY = touch.clientY - startY
  endY = touch.clientY

  if (swipeState.value === 'pending') {
    if (Math.max(Math.abs(deltaX), Math.abs(deltaY)) < DIRECTION_LOCK_DISTANCE) return

    if (deltaY > 0 && deltaY >= Math.abs(deltaX) * VERTICAL_DOMINANCE_RATIO) {
      swipeState.value = 'dragging'
    } else if (deltaY < 0 || Math.abs(deltaX) >= Math.abs(deltaY) * VERTICAL_DOMINANCE_RATIO) {
      swipeState.value = 'rejected'
      return
    } else {
      return
    }
  }

  if (swipeState.value !== 'dragging') return

  event.preventDefault()
  swipeOffset.value = Math.max(deltaY, 0)
}

function closeDistance() {
  const height = modalBoxRef.value?.offsetHeight || 0
  return Math.min(120, Math.max(72, height * 0.2))
}

function prefersReducedMotion() {
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

function onTouchEnd(event: TouchEvent) {
  if (swipeState.value === 'settling' || swipeState.value === 'dismissing') return
  if (swipeState.value !== 'dragging') {
    resetSwipe()
    return
  }

  const touch = event.changedTouches[0]
  if (touch) endY = touch.clientY

  const distance = Math.max(endY - startY, 0)
  const duration = Math.max(performance.now() - startTime, 1)
  const isFastFling = distance >= MIN_FLING_DISTANCE && distance / duration >= CLOSE_VELOCITY

  if (distance >= closeDistance() || isFastFling) {
    if (prefersReducedMotion()) {
      resetSwipe()
      close()
      return
    }

    swipeState.value = 'dismissing'
    swipeAnimating.value = true
    swipeOffset.value = modalBoxRef.value?.offsetHeight || window.innerHeight
    close()
    return
  }

  settleSwipe()
}

function onTouchCancel() {
  if (swipeState.value === 'dragging') {
    settleSwipe()
  } else {
    resetSwipe()
  }
}

function settleSwipe() {
  if (prefersReducedMotion() || swipeOffset.value === 0) {
    resetSwipe()
    return
  }

  swipeState.value = 'settling'
  swipeAnimating.value = true
  swipeOffset.value = 0
  settleTimer = setTimeout(resetSwipe, SETTLE_TIMEOUT)
}

function onBoxTransitionEnd(event: TransitionEvent) {
  if (event.propertyName === 'transform' && swipeState.value === 'settling') resetSwipe()
}

function resetSwipe() {
  clearTimeout(settleTimer)
  settleTimer = undefined
  swipeState.value = 'idle'
  swipeOffset.value = 0
  swipeAnimating.value = false
  startX = 0
  startY = 0
  startTime = 0
  endY = 0
}

function close() {
  isOpen.value = false
}
function enter() {
  emits('enter')
}
</script>

<style scoped>
.modal:not([open]) {
  display: none;
}

.modal {
  border: 0;
  opacity: 1;
}

.dialog-box {
  --dialog-top-space: max(0.75rem, env(safe-area-inset-top));
  --dialog-bottom-space: max(0.75rem, env(safe-area-inset-bottom));
  max-block-size: calc(100dvh - var(--dialog-top-space) - var(--dialog-bottom-space));
  border: 1px solid var(--app-border);
  border-radius: var(--app-panel-radius);
  box-shadow: var(--app-panel-shadow);
}

.dialog-header {
  display: flex;
  flex: none;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.375rem 0.75rem;
  padding-block: 0.375rem;
  padding-inline: var(--app-panel-padding) 0.5rem;
  border-block-end: 1px solid var(--app-border);
}

.dialog-title {
  flex: 1 1 8rem;
  min-inline-size: 0;
  overflow-wrap: anywhere;
}

.dialog-actions {
  display: flex;
  align-items: center;
  gap: 0.25rem;
  margin-inline-start: auto;
}

.dialog-close {
  min-inline-size: var(--app-icon-control-size);
  min-block-size: var(--app-icon-control-size);
}

.dialog-content {
  --dialog-padding: var(--app-panel-padding);
  min-block-size: 0;
  padding: var(--dialog-padding);
  overflow-y: auto;
  overscroll-behavior: contain;
}

.dialog-content-flush {
  --dialog-padding: 0rem;
}

.modal-enter-active,
.modal-leave-active {
  transition: background-color 0.25s ease-out;
}
.modal-enter-from,
.modal-leave-to {
  background-color: transparent;
}

.modal-enter-active .modal-box,
.modal-leave-active .modal-box {
  transition:
    transform 0.35s cubic-bezier(0.32, 0.72, 0, 1),
    opacity 0.25s ease-out;
}
.modal-enter-from .modal-box,
.modal-leave-to .modal-box {
  opacity: 0;
  transform: scale(0.95);
}

@media (width < 48rem) {
  .dialog-box {
    max-block-size: calc(100dvh - var(--dialog-top-space));
    border-radius: var(--app-panel-radius) var(--app-panel-radius) 0 0;
  }

  .dialog-content {
    padding-block-end: calc(var(--dialog-padding) + env(safe-area-inset-bottom));
  }

  .modal-enter-from .modal-box,
  .modal-leave-to .modal-box {
    transform: translateY(100%);
  }
}

@media (prefers-reduced-motion: reduce) {
  .modal-enter-active .modal-box,
  .modal-leave-active .modal-box {
    transition: none;
  }
  .modal-enter-from .modal-box,
  .modal-leave-to .modal-box {
    transform: none;
  }
}
</style>
