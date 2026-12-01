<template>
  <div class="space-y-4">
    <nav :aria-label="t('shellTools')">
      <h2 class="px-3 font-semibold">{{ t('shellTools') }}</h2>
      <ul class="menu w-full gap-1 p-1">
        <li v-for="item in tools" :key="item.key">
          <RouterLink v-slot="{ href, navigate }" :to="item.to" custom>
            <a
              :href="href"
              :aria-current="isCurrentTool(item.to) ? 'page' : undefined"
              :class="{ 'menu-active': isCurrentTool(item.to) }"
              class="min-h-11"
              @click="navigate($event); closeAfterLink($event)"
            >
              <component :is="item.icon" class="size-5 shrink-0" aria-hidden="true" />
              <span class="min-w-0 wrap-anywhere">{{ t(item.key) }}</span>
            </a>
          </RouterLink>
        </li>
      </ul>
    </nav>
    <nav :aria-label="t('settings')">
      <h2 class="px-3 font-semibold">
        <RouterLink v-slot="{ href, navigate }" :to="{ name: ROUTE_NAME.settings }" custom>
          <a
            :href="href"
            :aria-current="route.name === ROUTE_NAME.settings && !currentCategory ? 'page' : undefined"
            class="link link-hover"
            @click="navigate($event); closeAfterLink($event)"
          >{{ t('settings') }}</a>
        </RouterLink>
      </h2>
      <ul class="menu w-full gap-1 p-1">
        <li v-for="category in categories" :key="category.key">
          <RouterLink
            v-slot="{ href, navigate }"
            :to="{ name: ROUTE_NAME.settings, query: { section: category.key } }"
            custom
          >
            <a
              :href="href"
              :aria-current="currentCategory === category.key ? 'page' : undefined"
              :class="{ 'menu-active': currentCategory === category.key }"
              class="min-h-11"
              @click="navigate($event); closeAfterLink($event)"
            >
              <component :is="category.icon" class="size-5 shrink-0" aria-hidden="true" />
              <span class="min-w-0 wrap-anywhere">{{ t(SETTINGS_MENU_LABELS[category.key]) }}</span>
            </a>
          </RouterLink>
        </li>
      </ul>
    </nav>
  </div>
</template>

<script setup lang="ts">
import { panelOwnsRouting } from '@/assembly/managed-policy'
import { SETTINGS_CATEGORIES, SETTINGS_MENU_LABELS } from '@/config/settings-items'
import { ROUTE_ICON_MAP, ROUTE_NAME } from '@/constant'
import { isManagedPanel, managedRulesRoute } from '@/helper/managed-core'
import { visibleSectionKeys } from '@/helper/settings-section'
import { splitOverviewPage } from '@/store/settings'
import { ServerIcon } from '@heroicons/vue/24/outline'
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { RouterLink, useRoute } from 'vue-router'

const emit = defineEmits<{ navigate: [] }>()
const { t } = useI18n()
const route = useRoute()
const currentCategory = computed(() => route.name === ROUTE_NAME.settings ? route.query.section : undefined)
const categories = computed(() =>
  visibleSectionKeys.value.flatMap((key) =>
    SETTINGS_CATEGORIES.filter((category) => category.key === key),
  ),
)
const tools = computed(() => [
  ...(panelOwnsRouting.value ? [
    { key: 'managedChooseProxyNode', icon: ROUTE_ICON_MAP.proxies, to: { name: ROUTE_NAME.proxies } },
    { key: 'managedManageRules', icon: ROUTE_ICON_MAP.rules, to: managedRulesRoute },
  ] : []),
  ...(isManagedPanel ? [
    { key: 'managedCore', icon: ServerIcon, to: { name: 'managed-core' } },
  ] : []),
  ...(splitOverviewPage.value ? [
    { key: ROUTE_NAME.overview, icon: ROUTE_ICON_MAP.overview, to: { name: ROUTE_NAME.overview } },
  ] : []),
  {
    key: 'overviewSettings',
    icon: ROUTE_ICON_MAP.diagnostics,
    to: { name: ROUTE_NAME.diagnostics, hash: '#diagnostics-overview' },
  },
])

function closeAfterLink(event: MouseEvent) {
  if (event.button === 0 && !event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey) {
    emit('navigate')
  }
}

function isCurrentTool(target: { name: string; hash?: string }) {
  return route.name === target.name && route.hash === (target.hash ?? '')
}
</script>
