<template>
  <div
    ref="sidebarRef"
    class="sidebar border-base-300/30 bg-base-200 text-base-content scrollbar-hidden h-full overflow-x-hidden border-r p-2 transition-[width,padding] duration-320 ease-[cubic-bezier(0.34,0.1,0.2,1)] motion-reduce:transition-none"
    :class="isSidebarCollapsed ? 'w-18 px-0' : 'w-64'"
    @transitionend="handleTransitionEnd"
  >
    <div :class="twMerge('flex h-full flex-col gap-2', isSidebarCollapsed ? 'w-18 px-0' : 'w-60')">
      <WorkspaceNavigation
        class="min-h-0 flex-1 overflow-y-auto overscroll-contain p-1"
        :collapsed="isSidebarCollapsed"
      />
      <slot name="tools" />
      <template v-if="hasRoomForStatistics">
        <VerticalInfos v-if="isSidebarCollapsed && showStatisticsWhenSidebarCollapsed" />
        <template v-if="!isSidebarCollapsed">
          <OverviewCarousel />
          <SidebarStatistics />
        </template>
      </template>
      <div
        class="flex shrink-0 items-center gap-2"
        :class="isSidebarCollapsed ? 'justify-center' : 'px-2'"
      >
        <SidebarButtons />
        <BackendVersion v-if="!isSidebarCollapsed" class="min-w-0 text-sm" />
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import BackendVersion from '@/components/common/BackendVersion.vue'
import { isSidebarCollapsed, showStatisticsWhenSidebarCollapsed } from '@/store/settings'
import { useMediaQuery } from '@vueuse/core'
import { twMerge } from 'tailwind-merge'
import { ref } from 'vue'
import OverviewCarousel from './OverviewCarousel.vue'
import SidebarButtons from './SidebarButtons.vue'
import SidebarStatistics from './SidebarStatistics.vue'
import VerticalInfos from './VerticalInfos.vue'
import WorkspaceNavigation from './WorkspaceNavigation.vue'

const emit = defineEmits<{
  transitionend: []
}>()
const sidebarRef = ref<HTMLDivElement>()
const hasRoomForStatistics = useMediaQuery('(min-height: 36rem)')

const handleTransitionEnd = (e: TransitionEvent) => {
  if (e.target !== sidebarRef.value || e.propertyName !== 'width') return
  emit('transitionend')
}
</script>
