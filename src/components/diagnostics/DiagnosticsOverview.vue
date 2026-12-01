<template>
  <section
    id="diagnostics-overview"
    ref="overviewSection"
    class="min-w-0 scroll-mt-4 space-y-4"
    aria-labelledby="diagnostics-overview-title"
    tabindex="-1"
  >
    <h2
      id="diagnostics-overview-title"
      class="text-lg font-semibold text-balance"
    >
      {{ t('overviewSettings') }}
    </h2>

    <template v-if="!splitOverviewPage">
      <ChartsCard class="shadow-none" />
      <NetworkCard class="shadow-none" />
    </template>

    <div class="grid grid-cols-[repeat(auto-fit,minmax(min(100%,18rem),1fr))] gap-4">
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
  </section>
</template>

<script setup lang="ts">
import ChartsCard from '@/components/overview/ChartsCard.vue'
import NetworkCard from '@/components/overview/NetworkCard.vue'
import {
  autoConnectionCheck,
  autoIPCheck,
  numberOfChartsInSidebar,
  showStatisticsWhenSidebarCollapsed,
  splitOverviewPage,
} from '@/store/settings'
import { useTemplateRef, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute } from 'vue-router'

const { t } = useI18n()
const route = useRoute()
const overviewSection = useTemplateRef<HTMLElement>('overviewSection')

watch(
  [() => route.hash, overviewSection],
  ([hash, section]) => {
    if (hash !== '#diagnostics-overview' || !section) return
    section.focus({ preventScroll: true })
    section.scrollIntoView()
  },
  { flush: 'post' },
)
</script>
