<template>
  <div class="settings-grid">
    <h3 class="px-4 py-3 font-medium">{{ $t('overviewCardSettings') }}</h3>
    <Draggable
      v-model="orderedCards"
      :animation="150"
      ghost-class="ghost"
      handle=".drag-handle"
      item-key="card"
    >
      <template #item="{ element: cardKey }">
        <div class="setting-item mb-2">
          <Bars3Icon class="drag-handle text-base-content/50 h-5 w-5 shrink-0 cursor-move" />
          <label class="flex min-h-11 flex-1 items-center justify-between gap-2">
            <span class="setting-item-label">
              {{ $t(cardKeyToLabelMap[cardKey.card] || cardKey.card) }}
            </span>
            <input
              v-model="cardKey.visible"
              type="checkbox"
              class="toggle"
            />
          </label>
        </div>
      </template>
    </Draggable>
  </div>
</template>

<script setup lang="ts">
import { OVERVIEW_CARD } from '@/constant'
import { overviewCardOrder } from '@/store/settings'
import { Bars3Icon } from '@heroicons/vue/24/outline'
import { computed } from 'vue'
import Draggable from 'vuedraggable'

const cardKeyToLabelMap: Record<string, string> = {
  ChartsCard: 'chartsCard',
  NetworkCard: 'networkCard',
  ProviderTrafficOverview: 'providerTrafficOverview',
  TopologyCharts: 'topologyCharts',
  EarthGlobeCard: 'earthGlobeCard',
  ConnectionHistory: 'connectionHistory',
  RuleHitCountCard: 'ruleHitCountCard',
  HonkStatsCard: 'honkStatsCard',
}

const orderedCards = computed({
  get: () => overviewCardOrder.value,
  set: (newOrder: { card: OVERVIEW_CARD; visible: boolean }[]) => {
    overviewCardOrder.value = newOrder
  },
})
</script>

<style scoped>
.ghost {
  opacity: 0.5;
}
</style>
