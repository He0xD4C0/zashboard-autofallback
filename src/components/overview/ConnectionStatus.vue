<template>
  <article class="flex min-w-0 flex-col rounded-field border border-(--app-border) bg-(--app-surface-muted) p-(--app-panel-padding)">
    <div class="flex items-center justify-between">
      <h2 class="text-xs font-semibold tracking-wide text-(--app-text-muted)">
        {{ $t('latency') }}
      </h2>
      <button
        class="btn btn-ghost btn-sm btn-circle"
        type="button"
        :aria-label="$t('testLatency')"
        :disabled="isTesting"
        @click="getLatency"
      >
        <BoltIcon
          class="h-3.5 w-3.5"
          :class="isTesting ? 'animate-pulse' : ''"
        />
      </button>
    </div>

    <div class="mt-2 grid grid-cols-[repeat(auto-fit,minmax(min(100%,9rem),1fr))] gap-3">
      <div
        v-for="item in latencyItems"
        :key="item.name"
        class="flex min-w-0 flex-col gap-0.5"
      >
        <div class="flex items-center gap-1.5">
          <span class="inline-block w-16 shrink-0 text-xs text-(--app-text-muted)">{{
            item.name
          }}</span>
          <LatencyChart
            :data="item.values"
            :rounds="ROUNDS"
            class="min-w-0 flex-1"
          />
        </div>
        <div class="flex flex-wrap gap-x-4 text-[11px] tabular-nums">
          <template v-if="item.stats">
            <span
              v-for="stat in item.stats"
              :key="stat.label"
            >
              <span class="text-base-content/40 mr-1">{{ stat.label }}</span>
              <span :class="getColorForLatency(stat.value)">{{ stat.value }}ms</span>
            </span>
          </template>
          <span
            v-else
            class="text-base-content/30"
            >--</span
          >
        </div>
      </div>
    </div>
  </article>
</template>

<script setup lang="ts">
import {
  getBaiduLatencyAPI,
  getCloudflareLatencyAPI,
  getGithubLatencyAPI,
  getYouTubeLatencyAPI,
} from '@/api/latency'
import { baiduLatency, cloudflareLatency, githubLatency, youtubeLatency } from '@/helper/overview'
import { getColorForLatency } from '@/helper'
import { autoConnectionCheck } from '@/store/settings'
import { BoltIcon } from '@heroicons/vue/24/outline'
import { computed, onMounted, ref } from 'vue'
import LatencyChart from './LatencyChart.vue'

const ROUNDS = 10

const targets = [
  { name: 'Baidu', ref: baiduLatency, api: getBaiduLatencyAPI },
  { name: 'Cloudflare', ref: cloudflareLatency, api: getCloudflareLatencyAPI },
  { name: 'GitHub', ref: githubLatency, api: getGithubLatencyAPI },
  { name: 'YouTube', ref: youtubeLatency, api: getYouTubeLatencyAPI },
]

const isTesting = ref(false)

const computeStats = (values: number[]) => {
  const ok = values.filter((v) => v > 0).sort((a, b) => a - b)
  if (!ok.length) return null
  const avg = Math.round(ok.reduce((sum, v) => sum + v, 0) / ok.length)
  return [
    { label: 'min', value: ok[0] },
    { label: 'avg', value: avg },
    { label: 'max', value: ok[ok.length - 1] },
  ]
}

const latencyItems = computed(() =>
  targets.map((t) => ({ name: t.name, values: t.ref.value, stats: computeStats(t.ref.value) })),
)

const getLatency = async () => {
  if (isTesting.value) return
  isTesting.value = true
  targets.forEach((t) => (t.ref.value = []))

  try {
    await Promise.all(
      targets.map(async (t) => {
        for (let i = 0; i < ROUNDS; i++) {
          const res = await t.api()
          t.ref.value = [...t.ref.value, Math.round(res)]
        }
      }),
    )
  } finally {
    isTesting.value = false
  }
}

onMounted(() => {
  if (autoConnectionCheck.value && targets.every((t) => t.ref.value.length === 0)) {
    getLatency()
  }
})
</script>
