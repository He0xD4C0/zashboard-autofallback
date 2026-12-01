<template>
  <button
    type="button"
    class="btn btn-circle min-h-11 min-w-11"
    :aria-label="$t('toggleSidebar')"
    :aria-expanded="!isSidebarCollapsed"
    @click="isSidebarCollapsed = !isSidebarCollapsed"
  >
    <component
      :is="isSidebarCollapsed ? ArrowRightCircleIcon : ArrowLeftCircleIcon"
      class="size-5"
      aria-hidden="true"
    />
  </button>
</template>

<script setup lang="ts">
import { isSidebarCollapsed } from '@/store/settings'
import { ArrowLeftCircleIcon, ArrowRightCircleIcon } from '@heroicons/vue/24/outline'
</script>
