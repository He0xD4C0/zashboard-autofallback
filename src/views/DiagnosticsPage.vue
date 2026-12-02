<template>
  <main class="mx-auto w-full max-w-7xl min-w-0 space-y-5 px-4 pt-4 pb-24 sm:px-6 lg:pb-6">
    <header class="flex flex-wrap items-center justify-between gap-3">
      <h1 class="text-2xl font-semibold text-balance">{{ t('diagnostics') }}</h1>
      <button
        v-if="localBackend"
        type="button"
        class="btn min-h-11"
        :disabled="loading"
        @click="refresh"
      >
        {{ t('refresh') }}
      </button>
    </header>

    <DiagnosticsOverview />

    <div
      v-if="!localBackend"
      class="space-y-3"
    >
      <RouterLink
        class="btn min-h-11"
        :to="{ name: ROUTE_NAME.setup, query: { returnTo: ROUTE_NAME.diagnostics } }"
      >
        {{ t('setup') }}
      </RouterLink>
    </div>
    <div
      v-else
      class="space-y-6"
    >
      <p
        v-if="error"
        class="alert alert-error"
        role="alert"
      >
        {{ t('diagnosticUnavailable') }}
      </p>
      <p
        v-else-if="loading && !snapshot"
        role="status"
      >
        {{ t('diagnosticLoading') }}
      </p>

      <section class="space-y-3">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <h2 class="text-lg font-semibold text-balance">{{ t('diagnosticRoutes') }}</h2>
          <RouterLink
            v-if="routing?.source === 'panel'"
            class="btn min-h-11"
            :to="{ name: ROUTE_NAME.proxies }"
          >
            {{ t('managedChooseProxyNode') }}
          </RouterLink>
        </div>
        <ul
          v-if="!routeError && routes.length"
          class="grid grid-cols-[repeat(auto-fit,minmax(min(100%,14rem),1fr))] gap-3"
        >
          <li
            v-for="[name, node] in routes"
            :key="name"
            class="rounded-box border-base-300 bg-base-100 min-w-0 border p-3"
          >
            <div class="text-base-content/80 text-sm wrap-anywhere">{{ name }}</div>
            <strong class="font-medium wrap-anywhere">{{ node }}</strong>
          </li>
        </ul>
        <p
          v-else-if="routeError"
          role="status"
        >
          {{ t('diagnosticRoutesUnavailable') }}
        </p>
        <p v-else-if="!loading">{{ t('noData') }}</p>
      </section>

      <template v-if="snapshot">
        <section class="space-y-3">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <h2
              :id="scoresHeadingId"
              class="text-lg font-semibold text-balance"
            >
              {{ t('diagnosticScores') }}
            </h2>
            <div
              v-if="tableOverflows"
              class="flex gap-1"
            >
              <button
                type="button"
                class="btn btn-square min-h-11 min-w-11"
                :aria-label="t('diagnosticScrollLeft')"
                :aria-controls="scoresScrollerId"
                :aria-disabled="!canScrollLeft"
                :class="{ 'btn-disabled': !canScrollLeft }"
                @click="scrollScores(-1)"
              >
                <ChevronLeftIcon
                  class="size-5"
                  aria-hidden="true"
                />
              </button>
              <button
                type="button"
                class="btn btn-square min-h-11 min-w-11"
                :aria-label="t('diagnosticScrollRight')"
                :aria-controls="scoresScrollerId"
                :aria-disabled="!canScrollRight"
                :class="{ 'btn-disabled': !canScrollRight }"
                @click="scrollScores(1)"
              >
                <ChevronRightIcon
                  class="size-5"
                  aria-hidden="true"
                />
              </button>
            </div>
          </div>
          <dl class="flex flex-wrap gap-x-6 gap-y-2 text-sm">
            <div>
              <dt class="text-base-content/80">{{ t('diagnosticScores') }}</dt>
              <dd>{{ sampleTime(snapshot.scoresAt, snapshot.scoresMaxAge) }}</dd>
            </div>
            <div>
              <dt class="text-base-content/80">{{ t('diagnosticPurity') }}</dt>
              <dd>{{ sampleTime(snapshot.purityAt, snapshot.purityMaxAge) }}</dd>
            </div>
            <div v-if="snapshot.refresh">
              <dt class="text-base-content/80">{{ t('refresh') }}</dt>
              <dd>{{ statusOf(snapshot.refresh.status) }} · {{ date(snapshot.refresh.at) }}</dd>
            </div>
          </dl>
          <div
            v-if="snapshot.nodes.length"
            :id="scoresScrollerId"
            ref="scoresScroller"
            class="scores-scroller rounded-box border-base-300 bg-base-100 max-w-full overflow-x-auto overscroll-x-contain border focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-current"
            :class="{
              'cursor-grab': tableOverflows && !draggingScores,
              'cursor-grabbing select-none': draggingScores,
            }"
            :tabindex="tableOverflows ? 0 : undefined"
            role="region"
            :aria-labelledby="scoresHeadingId"
            :data-page-swipe-ignore="tableOverflows ? '' : undefined"
            @scroll.passive="updateScoresScroll"
            @pointerdown="startScoresDrag"
            @pointermove="moveScoresDrag"
            @pointerleave="leaveScoresDrag"
            @pointerup="stopScoresDrag"
            @pointercancel="stopScoresDrag"
            @lostpointercapture="stopScoresDrag"
          >
            <table
              ref="scoresTable"
              class="table-sm scores-table table whitespace-nowrap tabular-nums"
            >
              <caption class="sr-only">
                {{
                  t('diagnosticScores')
                }}
              </caption>
              <thead>
                <tr>
                  <th
                    class="scores-node"
                    scope="col"
                  >
                    {{ t('diagnosticNode') }}
                  </th>
                  <th scope="col">{{ t('diagnosticScores') }}</th>
                  <th scope="col">{{ t('diagnosticPurity') }}</th>
                  <th scope="col">{{ t('diagnosticRegion') }}</th>
                  <th
                    v-for="platform in platforms"
                    :key="platform"
                    scope="col"
                  >
                    {{ platform }}
                  </th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="node in snapshot.nodes"
                  :key="node.name"
                >
                  <th
                    class="scores-node font-medium"
                    scope="row"
                  >
                    <span>{{ node.name }}</span>
                  </th>
                  <td>
                    {{ node.score ?? '—' }}
                    <div
                      v-if="node.base != null"
                      class="text-xs opacity-70"
                    >
                      {{ node.base }}
                    </div>
                  </td>
                  <td>
                    {{ node.purity ?? '—' }}
                    <div
                      v-if="node.ip"
                      class="text-xs opacity-70"
                    >
                      {{ node.ip }}
                    </div>
                  </td>
                  <td>
                    {{ [node.region, node.country].filter(Boolean).join(' → ') || '—' }}
                    <div
                      v-if="node.regionMatch != null"
                      class="text-xs opacity-70"
                    >
                      {{
                        t(node.regionMatch ? 'diagnosticRegionMatch' : 'diagnosticRegionMismatch')
                      }}
                    </div>
                  </td>
                  <td
                    v-for="platform in platforms"
                    :key="platform"
                  >
                    <template v-if="node.platforms[platform]">
                      <div>{{ node.platforms[platform]?.score ?? '—' }}</div>
                      <div class="text-xs whitespace-nowrap opacity-70">
                        {{ platformDetails(node.platforms[platform]!) }}
                      </div>
                    </template>
                    <template v-else>—</template>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <p v-else>{{ t('diagnosticMissing') }}</p>
        </section>

        <section class="space-y-3">
          <h2 class="text-lg font-semibold text-balance">{{ t('diagnosticWatchdog') }}</h2>
          <ul
            v-if="snapshot.events.length"
            class="divide-base-300 rounded-box border-base-300 bg-base-100 divide-y border px-3"
          >
            <li
              v-for="(event, index) in snapshot.events"
              :key="index"
              class="flex min-w-0 flex-wrap gap-x-3 gap-y-1 py-3 text-sm wrap-anywhere"
            >
              <time :datetime="event.at || undefined">{{ date(event.at) }}</time>
              <strong>{{ event.scope === 'candidates' ? t('patrolCandidates') : event.group || t('diagnosticSummary') }}</strong>
              <span v-if="event.scope === 'candidates'">
                {{ event.candidates ? t('patrolNodeCounts', { healthy: event.ok, total: event.candidates, unknown: event.unmeasured }) : t('patrolNoNodes') }}
              </span>
              <span v-else-if="event.status !== 'summary'">{{ statusOf(event.status) }}</span>
              <span v-if="event.node">{{ event.previous || event.node }}</span>
              <span v-if="event.action">{{ t(actionLabels[event.action] || 'statusLabel') }}</span>
              <span v-if="event.selected">{{ event.node ? '' : event.previous }} → {{ event.selected }}</span>
              <span v-if="event.attempted">{{ t('patrolAttemptedNode', { node: event.attempted }) }}</span>
              <span v-if="event.targets != null">{{ event.ok ?? 0 }}/{{ event.targets }}</span>
              <span v-if="event.groups != null">
                {{ event.groups ? t('patrolGroupCounts', { problems: event.problems ?? 0, total: event.groups }) : t('patrolNoGroups') }}
              </span>
              <span v-if="event.reason">{{ t(patrolReasons[event.reason]) }}</span>
              <span v-if="event.failedAt">{{ t('patrolFirstFailure') }} {{ date(event.failedAt) }}</span>
              <span v-if="event.attemptedAt">{{ t('patrolAttemptedAt') }} {{ date(event.attemptedAt) }}</span>
              <span v-if="event.switchedAt">{{ t('patrolActivated') }} {{ date(event.switchedAt) }}</span>
              <span v-if="event.switchedAt">{{ t('patrolConfirmed') }} {{ event.confirmedAt ? date(event.confirmedAt) : t('diagnosticMissing') }}</span>
            </li>
          </ul>
          <p v-else>{{ t('diagnosticMissing') }}</p>
        </section>
      </template>
      <p
        v-else-if="!error && !loading"
        role="status"
      >
        {{ t('diagnosticMissing') }}
      </p>
    </div>
  </main>
</template>

<script setup lang="ts">
import DiagnosticsOverview from '@/components/diagnostics/DiagnosticsOverview.vue'
import { managedNodesUrl } from '@/helper/managed-core'
import { ROUTE_NAME } from '@/constant'
import { activeBackend as localBackend } from '@/store/setup'
import type { ManagedNodesState } from '@/types/managed-panel'
import { ChevronLeftIcon, ChevronRightIcon } from '@heroicons/vue/24/outline'
import { useIntervalFn, useResizeObserver } from '@vueuse/core'
import { computed, onBeforeUnmount, ref, useId, useTemplateRef, watch } from 'vue'
import { useI18n } from 'vue-i18n'

type Platform = {
  score: number | null
  availability: number | null
  median_ms: number | null
  jitter_ms: number | null
}

type Snapshot = {
  version: 1
  scoresAt: string | null
  purityAt: string | null
  scoresMaxAge: number
  purityMaxAge: number
  nodes: {
    name: string
    score: number | null
    base: number | null
    ip: string | null
    purity: number | null
    country: string
    region: string
    regionMatch: boolean | null
    platforms: Record<string, Platform>
  }[]
  events: {
    at: string | null
    status: string
    action: string | null
    group: string
    node: string
    previous: string
    selected: string
    attempted?: string
    groups?: number
    problems?: number
    targets?: number
    ok?: number
    scope?: 'candidates'
    candidates?: number
    unmeasured?: number
    reason?: 'hard-failure' | 'sustained-degradation' | 'no-active-node' | null
    failedAt?: string | null
    attemptedAt?: string | null
    switchedAt?: string | null
    confirmedAt?: string | null
  }[]
  refresh: { status: string; at: string } | null
}

type RouteRows = [label: string, node: string][]
type CurrentRouting =
  { source: 'panel'; state: ManagedNodesState } | { source: 'mihomo'; groups: RouteRows }

const { t, locale } = useI18n()
const api = new URL('./mihomo-api/', window.location.href)
const snapshot = ref<Snapshot | null>(null)
const routing = ref<CurrentRouting>()
const routeError = ref(false)
const error = ref(false)
const loading = ref(false)
let pending: AbortController | undefined

const scoresHeadingId = useId()
const scoresScrollerId = useId()
const scoresScroller = useTemplateRef<HTMLDivElement>('scoresScroller')
const scoresTable = useTemplateRef<HTMLTableElement>('scoresTable')
const tableOverflows = ref(false)
const canScrollLeft = ref(false)
const canScrollRight = ref(false)
const draggingScores = ref(false)
let scoresDrag: { pointer: number; x: number; y: number; scrollLeft: number } | undefined

const routes = computed<RouteRows>(() => {
  const current = routing.value
  if (!current) return []
  if (current.source === 'mihomo') return current.groups

  const { activeId, preferredId, nodes } = current.state
  const active = nodes.find((node) => node.id === activeId)
  const preferred = nodes.find((node) => node.id === preferredId)
  const rows: RouteRows = []
  if (active) rows.push([t('managedActiveNode'), active.name])
  if (preferred) rows.push([t('managedPreferredNode'), preferred.name])
  return rows
})

async function readRouting(options: RequestInit): Promise<CurrentRouting> {
  const response = await fetch(managedNodesUrl, options)
  if (response.status !== 404) {
    if (!response.ok) throw new Error('Panel routing unavailable')
    const state = (await response.json()) as ManagedNodesState
    if (!Array.isArray(state?.nodes)) throw new Error('Invalid Panel node list')
    return { source: 'panel', state }
  }

  const legacy = await fetch(new URL('proxies', api), options)
  if (!legacy.ok) throw new Error('Mihomo routing unavailable')
  const { proxies } = (await legacy.json()) as { proxies: Record<string, { now?: string }> }
  const groups = Object.entries(proxies).flatMap(([name, group]): RouteRows =>
    name !== 'GLOBAL' && group.now ? [[name, group.now]] : [],
  )
  return { source: 'mihomo', groups }
}

async function readSnapshot(options: RequestInit): Promise<Snapshot | null> {
  const response = await fetch(new URL('./autofallback/state.json', window.location.href), options)
  if (response.status === 404) return null
  if (!response.ok) throw new Error('Snapshot unavailable')
  const state = (await response.json()) as Snapshot
  if (state?.version !== 1) throw new Error('Unsupported snapshot')
  return state
}

const platforms = computed(() => [
  ...new Set(snapshot.value?.nodes.flatMap((n) => Object.keys(n.platforms))),
])
const date = (value: string | null) =>
  value ? new Date(value).toLocaleString(locale.value) : t('diagnosticMissing')
const sampleTime = (value: string | null, maxAge: number) =>
  value && Date.now() - Date.parse(value) > maxAge * 1000
    ? `${date(value)} · ${t('diagnosticStale')}`
    : date(value)
const platformDetails = (metric: Platform) =>
  [
    metric.availability == null ? '' : `${Math.round(metric.availability * 100)}%`,
    metric.median_ms == null ? '' : `${metric.median_ms} ms`,
    metric.jitter_ms == null ? '' : `±${metric.jitter_ms} ms`,
  ]
    .filter(Boolean)
    .join(' · ')

function updateScoresScroll() {
  const scroller = scoresScroller.value
  const max = scroller ? scroller.scrollWidth - scroller.clientWidth : 0
  const left = scroller?.scrollLeft ?? 0
  tableOverflows.value = max > 1
  canScrollLeft.value = left > 1
  canScrollRight.value = left < max - 1
}

useResizeObserver([scoresScroller, scoresTable], updateScoresScroll)
watch(scoresScroller, () => {
  stopScoresDrag()
  updateScoresScroll()
})

function scrollScores(direction: -1 | 1) {
  const scroller = scoresScroller.value
  if (!scroller || !(direction === -1 ? canScrollLeft.value : canScrollRight.value)) return
  const frozenWidth = scoresTable.value?.rows[0]?.cells[0]?.offsetWidth ?? 0
  scroller.scrollBy({ left: direction * Math.max(1, scroller.clientWidth - frozenWidth) })
}

function startScoresDrag(event: PointerEvent) {
  const scroller = scoresScroller.value
  if (
    !scroller ||
    !tableOverflows.value ||
    event.pointerType !== 'mouse' ||
    event.button !== 0 ||
    event.shiftKey ||
    event.target === scroller
  ) {
    return
  }
  scoresDrag = {
    pointer: event.pointerId,
    x: event.clientX,
    y: event.clientY,
    scrollLeft: scroller.scrollLeft,
  }
}

function moveScoresDrag(event: PointerEvent) {
  const scroller = scoresScroller.value
  if (!scroller || !scoresDrag || event.pointerId !== scoresDrag.pointer) return
  const dx = event.clientX - scoresDrag.x
  if (!draggingScores.value) {
    const dy = event.clientY - scoresDrag.y
    if (Math.max(Math.abs(dx), Math.abs(dy)) < 5) return
    if (Math.abs(dx) <= Math.abs(dy)) {
      stopScoresDrag()
      return
    }
    draggingScores.value = true
    scroller.setPointerCapture(event.pointerId)
    const selection = window.getSelection()
    if (selection && scroller.contains(selection.anchorNode)) selection.removeAllRanges()
  }
  event.preventDefault()
  scroller.scrollLeft = scoresDrag.scrollLeft - dx
}

function leaveScoresDrag() {
  if (!draggingScores.value) stopScoresDrag()
}

function stopScoresDrag() {
  scoresDrag = undefined
  draggingScores.value = false
}

const statusLabels: Record<string, string> = {
  ok: 'diagnosticHealthy',
  healthy: 'diagnosticHealthy',
  degraded: 'diagnosticDegraded',
  unmeasured: 'diagnosticMissing',
  'group-unreadable': 'diagnosticUnavailable',
  failed: 'diagnosticUnavailable',
  summary: 'diagnosticSummary',
}
const statusOf = (status: string) => t(statusLabels[status] || 'statusLabel')
const patrolReasons = {
  'hard-failure': 'patrolHardFailure',
  'sustained-degradation': 'patrolDegraded',
  'no-active-node': 'patrolNoActive',
} as const
const actionLabels: Record<string, string> = {
  switched: 'diagnosticSwitched',
  'switch-failed': 'patrolSwitchFailed',
  'selection-changed': 'diagnosticSelectionChanged',
  'reselect-unconfirmed': 'diagnosticUnconfirmed',
  'no-healthy-alternative': 'diagnosticNoAlternative',
}

async function refresh() {
  const backend = localBackend.value
  if (!backend || pending) return
  const controller = new AbortController()
  pending = controller
  const timer = window.setTimeout(() => controller.abort(), 8000)
  loading.value = true
  error.value = false
  const options: RequestInit = {
    headers: { Authorization: `Bearer ${backend.password}` },
    cache: 'no-store',
    redirect: 'error',
    signal: controller.signal,
  }
  try {
    const [nextRouting, nextSnapshot] = await Promise.allSettled([
      readRouting(options),
      readSnapshot(options),
    ])
    if (pending === controller) {
      routeError.value = nextRouting.status === 'rejected'
      error.value = nextSnapshot.status === 'rejected'
      if (nextRouting.status === 'fulfilled') routing.value = nextRouting.value
      if (nextSnapshot.status === 'fulfilled') snapshot.value = nextSnapshot.value
    }
  } finally {
    window.clearTimeout(timer)
    if (pending === controller) {
      pending = undefined
      loading.value = false
    }
  }
}

watch(
  localBackend,
  () => {
    pending?.abort()
    pending = undefined
    loading.value = false
    snapshot.value = null
    routing.value = undefined
    routeError.value = false
    error.value = false
    void refresh()
  },
  { immediate: true },
)
useIntervalFn(refresh, 30000)
onBeforeUnmount(() => {
  pending?.abort()
  pending = undefined
})
</script>

<style scoped>
.scores-scroller {
  container-type: inline-size;
}

.scores-table {
  inline-size: max-content;
  min-inline-size: 100%;
  border-collapse: separate;
  border-spacing: 0;
}

.scores-node {
  position: sticky;
  z-index: 1;
  inset-inline-start: 0;
  background: var(--color-base-100);
  border-inline-end: 1px solid var(--color-base-300);
}

.scores-table thead th {
  background: var(--color-base-200);
}

.scores-node span {
  display: block;
  max-inline-size: min(12rem, 30vw);
  max-inline-size: min(12rem, 38cqi);
  white-space: normal;
  overflow-wrap: anywhere;
}
</style>
