<template>
  <div
    class="home-page bg-base-200 flex size-full min-w-0"
    :class="sidebarLayoutCollapsed ? 'sidebar-collapsed' : 'sidebar-expanded'"
  >
    <div
      v-if="!isMiddleScreen"
      class="relative z-40 flex-none overflow-visible transition-none"
      :class="sidebarLayoutCollapsed ? 'w-18' : 'w-64'"
    >
      <SideBar
        class="absolute inset-y-0 left-0"
        :routes="primaryRoutes"
        @transitionend="syncSidebarLayoutState"
      >
        <template
          v-if="hasPageSettings && !isWideWorkspace"
          #tools
        >
          <button
            type="button"
            class="btn btn-sm h-auto min-h-11 w-full gap-1.5 px-2 py-2"
            :class="isSidebarCollapsed ? 'flex-col text-xs' : 'justify-start'"
            aria-haspopup="dialog"
            :aria-expanded="settingsOpen"
            :aria-controls="settingsDialogId"
            @click="settingsOpen = true"
          >
            <AdjustmentsHorizontalIcon
              class="size-5 shrink-0"
              aria-hidden="true"
            />
            <span class="leading-tight wrap-anywhere">{{ t('shellPageSettings') }}</span>
          </button>
        </template>
      </SideBar>
    </div>
    <RouterView v-slot="{ Component, route }">
      <div
        class="relative min-w-0 flex-1 overflow-hidden"
        ref="swiperRef"
      >
        <div
          ref="pageRef"
          class="absolute flex h-full w-full flex-col overflow-y-auto"
        >
          <Transition
            :name="pageTransitionName"
            :mode="pageTransitionMode"
            @before-leave="onPageBeforeLeave"
          >
            <Component :is="Component" />
          </Transition>
        </div>

        <template v-if="isMiddleScreen">
          <nav
            class="tab-bar absolute z-30"
            :aria-label="t('shellNavigation')"
            :style="{
              bottom: 'calc(var(--spacing) * 2 + env(safe-area-inset-bottom))',
              '--tab-count': primaryRoutes.length + Number(hasPageSettings),
              '--tab-index': tabIndex,
            }"
            ref="dockRef"
          >
            <span
              v-if="tabIndex >= 0"
              class="tab-bar-indicator"
            />
            <button
              v-for="r in primaryRoutes"
              :key="r"
              type="button"
              @click="router.push({ name: r, replace: true })"
              class="tab-bar-item"
              :aria-current="r === route.name ? 'page' : undefined"
            >
              <component
                :is="ROUTE_ICON_MAP[r]"
                class="tab-bar-icon"
                aria-hidden="true"
              />
              <span class="tab-bar-label">
                {{ $t(r) }}
              </span>
            </button>
            <button
              v-if="hasPageSettings"
              type="button"
              class="tab-bar-item"
              aria-haspopup="dialog"
              :aria-label="t('shellPageSettings')"
              :title="t('shellPageSettings')"
              :aria-expanded="settingsOpen"
              :aria-controls="settingsDialogId"
              @click="settingsOpen = true"
            >
              <AdjustmentsHorizontalIcon
                class="tab-bar-icon"
                aria-hidden="true"
              />
              <span class="tab-bar-label">{{ t('shellPageSettings') }}</span>
            </button>
          </nav>
          <div
            class="fixed bottom-0 z-10 w-full"
            style="
              background: linear-gradient(
                to top,
                rgba(0, 0, 0, 0.18) 0%,
                rgba(0, 0, 0, 0.1) 30%,
                rgba(0, 0, 0, 0.04) 60%,
                rgba(0, 0, 0, 0.01) 85%,
                rgba(0, 0, 0, 0) 100%
              );
              height: env(safe-area-inset-bottom);
            "
          ></div>
        </template>
      </div>
    </RouterView>
    <aside
      v-if="hasPageSettings && isWideWorkspace"
      ref="settingsAside"
      class="border-base-300/50 bg-base-200 w-72 shrink-0 overflow-y-auto overscroll-contain border-s p-4"
      :aria-label="t('shellPageSettings')"
      tabindex="-1"
    >
      <h2 class="mb-4 font-semibold">{{ t('shellPageSettings') }}</h2>
      <div
        :key="route.name"
        ref="settingsPane"
      />
    </aside>
    <dialog
      v-else-if="hasPageSettings"
      :id="settingsDialogId"
      ref="settingsDialog"
      class="page-settings-dialog rounded-box border-base-300 bg-base-100 text-base-content border shadow-xl"
      :aria-label="t('shellPageSettings')"
      @close="settingsOpen = false"
      @click.self="settingsOpen = false"
    >
      <div class="flex max-h-[inherit] flex-col">
        <header
          class="border-base-300 flex shrink-0 items-center justify-between gap-3 border-b px-4 py-2"
        >
          <h2 class="font-semibold">{{ t('shellPageSettings') }}</h2>
          <button
            type="button"
            class="btn btn-circle btn-ghost min-h-11 min-w-11"
            :aria-label="t('close')"
            autofocus
            @click="settingsOpen = false"
          >
            <XMarkIcon
              class="size-5"
              aria-hidden="true"
            />
          </button>
        </header>
        <div
          ref="settingsPane"
          class="min-h-0 min-w-0 overflow-y-auto overscroll-contain p-4"
        />
      </div>
    </dialog>
  </div>
</template>

<script setup lang="ts">
import { isBackendAvailable } from '@/assembly/probe'
import { panelOwnsRouting } from '@/assembly/managed-policy'
import { startBackendSession } from '@/assembly/session'
import { pageSettingsTarget } from '@/components/sidebar/PageSettings.vue'
import SideBar from '@/components/sidebar/SideBar.vue'
import { dockTop } from '@/helper/padding-views'
import { checkUIUpdate } from '@/assembly/version'
import { pageTransitionMode, pageTransitionName } from '@/helper/page-transition'
import { useDialogOpenState } from '@/composables/use-dialog-state'
import { useSwipeRouter } from '@/composables/use-swipe-router'
import { ROUTE_ICON_MAP, ROUTE_NAME } from '@/constant'
import { renderRoutes } from '@/helper'
import { isMiddleScreen, isWideWorkspace } from '@/helper/utils'
import { fetchProxies } from '@/assembly/proxies'
import { isSidebarCollapsed } from '@/store/settings'
import { activeBackend, activeUuid } from '@/store/setup'
import { AdjustmentsHorizontalIcon, XMarkIcon } from '@heroicons/vue/24/outline'
import { useDocumentVisibility, useElementBounding } from '@vueuse/core'
import { computed, provide, ref, useId, useTemplateRef, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { RouterView, useRoute, useRouter } from 'vue-router'

const { t } = useI18n()
const route = useRoute()
const router = useRouter()
const { swiperRef, pageRef, onPageBeforeLeave } = useSwipeRouter()
const sidebarLayoutCollapsed = ref(isSidebarCollapsed.value)
const primaryRoutes = renderRoutes
const tabIndex = computed(() => primaryRoutes.value.findIndex((name) => name === route.name))
const pageSettingsRoutes = new Set<string>([
  ROUTE_NAME.diagnostics,
  ROUTE_NAME.exits,
  ROUTE_NAME.overview,
  ROUTE_NAME.connections,
  ROUTE_NAME.rules,
  ROUTE_NAME.logs,
])
const hasPageSettings = computed(() =>
  route.name === ROUTE_NAME.proxies
    ? panelOwnsRouting.value
    : typeof route.name === 'string' && pageSettingsRoutes.has(route.name),
)
const settingsOpen = ref(false)
useDialogOpenState(settingsOpen)
const settingsDialogId = useId()
const settingsDialog = useTemplateRef<HTMLDialogElement>('settingsDialog')
const settingsAside = useTemplateRef<HTMLElement>('settingsAside')
provide(pageSettingsTarget, useTemplateRef<HTMLElement>('settingsPane'))

watch(
  [settingsOpen, settingsDialog],
  ([open, dialog]) => {
    if (!dialog || dialog.open === open) return
    if (open) dialog.showModal()
    else dialog.close()
  },
  { flush: 'post' },
)

const opensOverviewSettings = computed(
  () => route.name === ROUTE_NAME.diagnostics && route.hash === '#diagnostics-overview',
)

watch(
  [() => route.name, opensOverviewSettings],
  () => {
    settingsOpen.value = opensOverviewSettings.value && !isWideWorkspace.value
  },
  { immediate: true, flush: 'post' },
)

watch(
  [opensOverviewSettings, settingsAside],
  ([open, aside]) => {
    if (open) aside?.focus()
  },
  { flush: 'post' },
)

watch(isWideWorkspace, (wide) => {
  if (wide) settingsOpen.value = false
})

const dockRef = ref<HTMLDivElement>()
const { top: dockRefTop } = useElementBounding(dockRef)

const syncSidebarLayoutState = () => {
  sidebarLayoutCollapsed.value = isSidebarCollapsed.value
}

watch(isSidebarCollapsed, (value) => {
  if (value) {
    sidebarLayoutCollapsed.value = true
  }
})

watch(
  isMiddleScreen,
  (value) => {
    if (!value) {
      sidebarLayoutCollapsed.value = isSidebarCollapsed.value
    }
  },
  { immediate: true },
)

watch(
  dockRefTop,
  () => {
    dockTop.value = window.innerHeight - dockRefTop.value
  },
  { immediate: true },
)

const documentVisible = useDocumentVisibility()

watch(
  documentVisible,
  async () => {
    if (!activeBackend.value || documentVisible.value !== 'visible') return

    const uuid = activeBackend.value.uuid

    if (await isBackendAvailable(activeBackend.value)) return
    if (uuid === activeUuid.value) startBackendSession()
  },
  {
    immediate: true,
  },
)

watch(documentVisible, () => {
  if (documentVisible.value !== 'visible') return
  fetchProxies()
})

checkUIUpdate().catch(() => {})
</script>

<style>
.page-settings-dialog {
  position: fixed;
  inset-block: 0;
  inset-inline: auto 0;
  margin-block: auto;
  margin-inline: auto 0.5rem;
  inline-size: min(100% - 1rem, 25rem);
  max-block-size: calc(100dvb - 1rem - env(safe-area-inset-bottom));
  padding: 0;
}

.page-settings-dialog::backdrop {
  background: oklch(0% 0 0 / 0.4);
}

.tab-bar {
  --tab-inline-padding: 0.25rem;
  display: flex;
  inset-inline: 0.75rem;
  height: 3.875rem;
  padding-block: 0.25rem;
  padding-inline: var(--tab-inline-padding);
  border-radius: 9999px;
  background-color: color-mix(in oklab, var(--color-base-100) 20%, transparent);
  -webkit-backdrop-filter: blur(20px) saturate(180%);
  backdrop-filter: blur(20px) saturate(180%);
  border: 1px solid color-mix(in srgb, var(--color-base-content) 8%, transparent);
  box-shadow:
    0 4px 16px color-mix(in srgb, var(--color-base-content) 6%, transparent),
    inset 0 1px 0 color-mix(in srgb, white 35%, transparent),
    inset 0 0 0 1px color-mix(in srgb, white 6%, transparent);
}

@media (max-width: 24rem) {
  .tab-bar {
    --tab-inline-padding: 0.125rem;
    inset-inline: 0.125rem;
  }
}

.tab-bar-indicator {
  position: absolute;
  top: 0.25rem;
  bottom: 0.25rem;
  inset-inline-start: var(--tab-inline-padding);
  width: calc((100% - 2 * var(--tab-inline-padding)) / var(--tab-count));
  border-radius: 9999px;
  background-color: color-mix(in srgb, var(--color-base-content) 9%, transparent);
  transform: translateX(calc(100% * var(--tab-index)));
  transition: transform 0.45s cubic-bezier(0.32, 0.72, 0, 1);
  pointer-events: none;
}

.tab-bar-item {
  position: relative;
  display: flex;
  min-width: 0;
  flex: 1 1 0;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 0.125rem;
  border-radius: 9999px;
  color: color-mix(in srgb, var(--color-base-content) 75%, transparent);
  outline: none;
  cursor: pointer;
  user-select: none;
  -webkit-tap-highlight-color: transparent;
  transition:
    color 0.2s ease,
    transform 0.2s cubic-bezier(0.32, 0.72, 0, 1);
}

.tab-bar-item:active {
  transform: scale(0.92);
}

.tab-bar-item[aria-current='page'] {
  color: var(--color-primary);
}

.tab-bar-item:focus-visible {
  outline: 2px solid var(--color-primary);
  outline-offset: -2px;
}

.tab-bar-icon {
  width: 1.3rem;
  height: 1.3rem;
  flex-shrink: 0;
}

.tab-bar-label {
  max-width: 100%;
  overflow: hidden;
  font-size: 0.625rem;
  font-weight: 500;
  line-height: 0.75rem;
  letter-spacing: 0.01em;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.tab-bar-item[aria-current='page'] .tab-bar-label {
  font-weight: 600;
}

@media (prefers-reduced-motion: reduce) {
  .tab-bar-indicator,
  .tab-bar-item {
    transition: none;
  }
}

.slide-right-enter-active,
.slide-right-leave-active,
.slide-left-enter-active,
.slide-left-leave-active {
  transition: transform var(--page-transition-duration) var(--page-transition-ease);
  position: absolute;
  left: 0;
  top: 0;
  width: 100%;
  height: 100%;
  will-change: transform;
  backface-visibility: hidden;
}

.slide-left-enter-from {
  transform: translateX(calc(100% + var(--swipe-offset, 0px)));
}
.slide-left-enter-to {
  transform: translateX(0);
}
.slide-left-leave-from {
  transform: translateX(var(--swipe-offset, 0px));
}
.slide-left-leave-to {
  transform: translateX(-100%);
}

.slide-right-enter-from {
  transform: translateX(calc(-100% + var(--swipe-offset, 0px)));
}
.slide-right-enter-to {
  transform: translateX(0);
}
.slide-right-leave-from {
  transform: translateX(var(--swipe-offset, 0px));
}
.slide-right-leave-to {
  transform: translateX(100%);
}

.page-enter-active,
.page-leave-active {
  transition: opacity 0.2s ease-in-out;
  will-change: opacity;
}
.page-enter-from,
.page-leave-to {
  opacity: 0;
}

.custom-background :is(.page-enter-active, .page-leave-active) {
  transition: none;
  will-change: auto;
}
.custom-background :is(.page-enter-from, .page-leave-to) {
  opacity: 1;
}

@media (prefers-reduced-motion: reduce) {
  .slide-right-enter-active,
  .slide-right-leave-active,
  .slide-left-enter-active,
  .slide-left-leave-active,
  .page-enter-active,
  .page-leave-active {
    transition-duration: 0.01ms;
  }
}
</style>
