<template>
  <section
    v-if="!splitOverviewPage"
    id="diagnostics-overview"
    class="min-w-0 space-y-4"
    aria-labelledby="diagnostics-overview-title"
  >
    <h2
      id="diagnostics-overview-title"
      class="text-lg font-semibold text-balance"
    >
      {{ t('overview') }}
    </h2>

    <ChartsCard class="shadow-none" />
    <NetworkCard class="shadow-none" />
  </section>

  <PageSettings :route-name="ROUTE_NAME.diagnostics">
    <div class="space-y-4">
      <h3 class="text-sm font-medium">{{ t('overviewSettings') }}</h3>
      <fieldset class="rounded-box border-base-300 bg-base-100 min-w-0 border px-4 py-2">
        <legend class="px-1 text-sm font-medium">{{ t('settingsSectionCardsLayout') }}</legend>
        <label class="flex min-h-11 cursor-pointer items-center justify-between gap-3">
          <span class="text-sm">{{ t('splitOverviewPage') }}</span>
          <input
            v-model="splitOverviewPage"
            class="toggle shrink-0"
            type="checkbox"
          />
        </label>
      </fieldset>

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
import ChartsCard from '@/components/overview/ChartsCard.vue'
import NetworkCard from '@/components/overview/NetworkCard.vue'
import PageSettings from '@/components/sidebar/PageSettings.vue'
import { ROUTE_NAME } from '@/constant'
import {
  autoConnectionCheck,
  autoIPCheck,
  numberOfChartsInSidebar,
  showStatisticsWhenSidebarCollapsed,
  splitOverviewPage,
} from '@/store/settings'
import { useI18n } from 'vue-i18n'

const { t } = useI18n()
</script>
