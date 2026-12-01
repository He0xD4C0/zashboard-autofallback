<template>
  <CtrlsBar>
    <div class="flex h-12 flex-row items-center gap-2 p-2 text-sm">
      <span class="truncate overflow-hidden">
        {{ getLabelFromBackend(activeBackend!) }}
      </span>
      <span class="mx-1">|</span>
      <BackendVersion />
    </div>
    <PageSettings :route-name="ROUTE_NAME.overview">
      <OverviewCardSettings />
    </PageSettings>
  </CtrlsBar>
</template>

<script setup lang="ts">
import BackendVersion from '@/components/common/BackendVersion.vue'
import OverviewCardSettings from '@/components/overview/OverviewCardSettings.vue'
import PageSettings from '@/components/sidebar/PageSettings.vue'
import { useCtrlsBar } from '@/composables/use-ctrls-bar'
import { ROUTE_NAME } from '@/constant'
import { getLabelFromBackend } from '@/helper/utils'
import { activeBackend } from '@/store/setup'
import CtrlsBar from '../common/CtrlsBar.vue'

useCtrlsBar()
</script>
