<template>
  <section
    id="diagnostics-overview"
    class="min-w-0 space-y-4"
    aria-labelledby="diagnostics-overview-title"
  >
    <header class="flex flex-wrap items-center justify-between gap-2">
      <h2
        id="diagnostics-overview-title"
        class="text-lg font-semibold text-balance"
      >
        {{ t('overview') }}
      </h2>
      <div
        v-if="activeBackend"
        class="text-base-content/70 flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1 text-sm"
      >
        <span class="min-w-0 wrap-anywhere">{{ getLabelFromBackend(activeBackend) }}</span>
        <BackendVersion class="min-w-0" />
      </div>
    </header>

    <component
      v-for="card in visibleCards"
      :key="card"
      :is="cardComponents[card]"
      class="shadow-none"
    />
  </section>

  <PageSettings :route-name="ROUTE_NAME.diagnostics">
    <div
      id="diagnostics-overview-settings"
      class="space-y-4"
    >
      <h3 class="text-sm font-medium">{{ t('overviewSettings') }}</h3>
      <OverviewCardSettings />

      <fieldset class="rounded-box border-base-300 bg-base-100 min-w-0 border px-4 py-2">
        <legend class="px-1 text-sm font-medium">{{ t('settingsSectionStartupChecks') }}</legend>
        <label class="flex min-h-11 cursor-pointer items-center justify-between gap-3">
          <span class="text-sm">{{ t('autoIPCheckWhenStart') }}</span>
          <input
            v-model="autoIPCheck"
            class="toggle shrink-0"
            type="checkbox"
          />
        </label>
        <label class="flex min-h-11 cursor-pointer items-center justify-between gap-3">
          <span class="text-sm">{{ t('autoConnectionCheckWhenStart') }}</span>
          <input
            v-model="autoConnectionCheck"
            class="toggle shrink-0"
            type="checkbox"
          />
        </label>
      </fieldset>

      <fieldset class="rounded-box border-base-300 bg-base-100 min-w-0 border px-4 py-2">
        <legend class="px-1 text-sm font-medium">{{ t('settingsSectionDesktopSidebar') }}</legend>
        <label class="flex min-h-11 cursor-pointer items-center justify-between gap-3">
          <span class="text-sm">{{ t('showStatisticsWhenSidebarCollapsed') }}</span>
          <input
            v-model="showStatisticsWhenSidebarCollapsed"
            class="toggle shrink-0"
            type="checkbox"
          />
        </label>
        <label class="flex min-h-11 cursor-pointer items-center justify-between gap-3">
          <span class="text-sm">{{ t('numberOfChartsInSidebar') }}</span>
          <select
            v-model.number="numberOfChartsInSidebar"
            class="select min-h-11 w-20 shrink-0"
          >
            <option
              v-for="value in 3"
              :key="value"
              :value="value"
            >
              {{ value }}
            </option>
          </select>
        </label>
      </fieldset>
    </div>
  </PageSettings>
</template>

<script setup lang="ts">
import BackendVersion from '@/components/common/BackendVersion.vue'
import ChartsCard from '@/components/overview/ChartsCard.vue'
import ConnectionHistory from '@/components/overview/ConnectionHistory.vue'
import HonkStatsCard from '@/components/overview/HonkStatsCard.vue'
import NetworkCard from '@/components/overview/NetworkCard.vue'
import OverviewCardSettings from '@/components/overview/OverviewCardSettings.vue'
import ProviderTrafficOverview from '@/components/overview/ProviderTrafficOverview.vue'
import RuleHitCountCard from '@/components/overview/RuleHitCountCard.vue'
import TopologyCharts from '@/components/overview/TopologyCharts.vue'
import PageSettings from '@/components/sidebar/PageSettings.vue'
import { ROUTE_NAME, type OVERVIEW_CARD } from '@/constant'
import { getLabelFromBackend } from '@/helper/utils'
import {
  autoConnectionCheck,
  autoIPCheck,
  numberOfChartsInSidebar,
  overviewCardOrder,
  showStatisticsWhenSidebarCollapsed,
} from '@/store/settings'
import { activeBackend } from '@/store/setup'
import { computed, defineAsyncComponent, type Component } from 'vue'
import { useI18n } from 'vue-i18n'

const { t } = useI18n()
const visibleCards = computed(() =>
  overviewCardOrder.value.filter(({ visible }) => visible).map(({ card }) => card),
)

const cardComponents: Record<OVERVIEW_CARD, Component> = {
  ChartsCard,
  NetworkCard,
  EarthGlobeCard: defineAsyncComponent(() => import('@/components/overview/EarthGlobeCard.vue')),
  TopologyCharts,
  ProviderTrafficOverview,
  ConnectionHistory,
  RuleHitCountCard,
  HonkStatsCard,
}
</script>
