<template>
  <div class="charts-card base-container w-full p-(--app-panel-padding)">
    <div class="charts-card-grid">
      <article class="traffic-metric">
        <h2 class="metric-label">
          {{ $t('upload') }}
        </h2>
        <div class="flex flex-wrap items-baseline gap-x-1.5">
          <span class="metric-value">{{ ulSpeedParts.value }}</span>
          <span class="text-sm text-(--app-text-muted)">{{ ulSpeedParts.unit }}/s</span>
        </div>
        <div class="metric-chart">
          <SparklineChart
            :data="uploadSpeedHistory"
            :y-axis-floor="60000"
            :window-seconds="timeSaved"
            color="secondary"
            :name="t('upload')"
            :label-formatter="speedLabelFormatter"
            :tooltip-formatter="speedTooltipFormatter"
          />
        </div>
        <div class="text-xs text-(--app-text-muted)">{{ $t('total') }} {{ ulTotalStr }}</div>
      </article>

      <article class="traffic-metric">
        <h2 class="metric-label">
          {{ $t('download') }}
        </h2>
        <div class="flex flex-wrap items-baseline gap-x-1.5">
          <span class="metric-value">{{ dlSpeedParts.value }}</span>
          <span class="text-sm text-(--app-text-muted)">{{ dlSpeedParts.unit }}/s</span>
        </div>
        <div class="metric-chart">
          <SparklineChart
            :data="downloadSpeedHistory"
            :y-axis-floor="60000"
            :window-seconds="timeSaved"
            :name="t('download')"
            :label-formatter="speedLabelFormatter"
            :tooltip-formatter="speedTooltipFormatter"
          />
        </div>
        <div class="text-xs text-(--app-text-muted)">{{ $t('total') }} {{ dlTotalStr }}</div>
      </article>

      <article class="traffic-metric charts-card-connections">
        <h2 class="metric-label">
          {{ $t('connections') }}
        </h2>
        <div class="metric-value">
          {{ connectionCount }}
        </div>
        <div class="metric-chart">
          <SparklineChart
            :data="connectionsHistory"
            :y-axis-floor="10"
            :window-seconds="timeSaved"
            :name="t('connections')"
            :label-formatter="connLabelFormatter"
            :tooltip-formatter="connTooltipFormatter"
          />
        </div>
        <div class="text-xs text-(--app-text-muted)">{{ $t('memoryUsage') }} {{ memoryStr }}</div>
      </article>
    </div>
  </div>
</template>

<script setup lang="ts">
import { activeConnections, downloadTotal, uploadTotal } from '@/assembly/connections'
import {
  connectionsHistory,
  downloadSpeed,
  downloadSpeedHistory,
  memory,
  timeSaved,
  uploadSpeed,
  uploadSpeedHistory,
} from '@/assembly/overview'
import SparklineChart from '@/components/charts/SparklineChart.vue'
import {
  formatHistoryTooltipParam,
  formatTimeSeriesTooltipParam,
} from '@/components/charts/chart-tooltip'
import type { ChartTooltipParam } from '@/components/charts/chart-types'
import { prettyBytesHelper } from '@/helper/utils'
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'

const { t } = useI18n()

const splitBytes = (bytes: number) => {
  const str = prettyBytesHelper(bytes, { binary: false })
  const match = str.match(/^([\d.]+)\s*(.*)$/)
  return match ? { value: match[1], unit: match[2] } : { value: str, unit: '' }
}

const ulSpeedParts = computed(() => splitBytes(uploadSpeed.value))
const dlSpeedParts = computed(() => splitBytes(downloadSpeed.value))
const ulTotalStr = computed(() => prettyBytesHelper(uploadTotal.value))
const dlTotalStr = computed(() => prettyBytesHelper(downloadTotal.value))
const connectionCount = computed(() => activeConnections.value.length)
const memoryStr = computed(() => prettyBytesHelper(memory.value, { binary: true }))

const speedLabelFormatter = (value: number) => {
  return `${prettyBytesHelper(value, { maximumFractionDigits: 0, binary: false })}/s`
}

const speedTooltipFormatter = (value: ChartTooltipParam[]) => {
  return value
    .map((item) => formatHistoryTooltipParam(item, { binary: false, suffix: '/s' }))
    .join('')
}

const connLabelFormatter = (value: number) => {
  return `${value}`
}

const connTooltipFormatter = (value: ChartTooltipParam[]) => {
  return value.map((item) => formatTimeSeriesTooltipParam(item, String)).join('\n')
}
</script>

<style scoped>
.charts-card {
  container: traffic / inline-size;
}

.charts-card-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: var(--app-page-gap);
}

.traffic-metric {
  display: flex;
  flex-direction: column;
  gap: 0.375rem;
  min-inline-size: 0;
  padding: var(--app-panel-padding);
  border: 1px solid var(--app-border);
  border-radius: var(--radius-field);
  background: var(--app-surface-muted);
}

.metric-label {
  color: var(--app-text-muted);
  font-size: 0.75rem;
  font-weight: 600;
  letter-spacing: 0.04em;
}

.metric-value {
  font-size: clamp(1.5rem, 1.125rem + 2cqi, 2.25rem);
  font-variant-numeric: tabular-nums;
  font-weight: 600;
  line-height: 1.1;
}

.metric-chart {
  block-size: clamp(3.25rem, 8cqi, 5.25rem);
  margin-block-start: auto;
}

@container traffic (inline-size >= 16rem) {
  .charts-card-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .charts-card-connections {
    grid-column: 1 / -1;
  }
}

@container traffic (inline-size >= 38rem) {
  .charts-card-grid {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }

  .charts-card-connections {
    grid-column: auto;
  }
}
</style>
