<template>
  <main class="mx-auto w-full max-w-4xl space-y-5 px-4 pt-4 pb-24 sm:px-6 lg:pb-6">
    <header class="flex flex-wrap items-center justify-between gap-3">
      <div>
        <RouterLink
          v-if="parent"
          :to="{ name: parent }"
          class="btn btn-ghost btn-sm min-h-11"
        >
          <ChevronLeftIcon class="size-4" aria-hidden="true" />
          {{ t(routeLabel(parent)) }}
        </RouterLink>
        <h1 class="text-2xl font-semibold text-balance">{{ t(routeLabel(pageName)) }}</h1>
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <button type="button" class="btn min-h-11" @click="customizationOpen = true">
          {{ t('customizeSettingsPage') }}
        </button>
        <button v-if="isPWA" type="button" class="btn min-h-11" @click="refreshPages">
          {{ t('refresh') }}
        </button>
      </div>
    </header>

    <SettingsSearch
      class="max-w-md"
      @select="openSetting"
      @customize="customizationOpen = true"
    />

    <p v-if="isSettingHidden(category)" class="text-sm" role="status">
      {{ t('noVisibleSettingsCategories') }}
    </p>
    <div
      v-for="(component, key) in categoryComponents"
      v-show="key === category && !isSettingHidden(category)"
      :key="key"
      :data-category-key="key"
    >
      <component :is="component" />
    </div>

    <SettingsCustomizationDialog v-model="customizationOpen" />
  </main>
</template>

<script setup lang="ts">
import BackendSettings from '@/components/settings/backend/BackendSettings.vue'
import ConnectionsSettings from '@/components/settings/connections/ConnectionsSettings.vue'
import ZashboardSettings from '@/components/settings/general/ZashboardSettings.vue'
import ProxiesSettings from '@/components/settings/proxies/ProxiesSettings.vue'
import SettingsCustomizationDialog from '@/components/settings/SettingsCustomizationDialog.vue'
import SettingsSearch from '@/components/settings/SettingsSearch.vue'
import { revealPageSettings } from '@/components/sidebar/PageSettings.vue'
import { routeLabel, settingsCategoryRoutes, workspacePrimaryRoute } from '@/config/workspace-navigation'
import { SETTINGS_MENU_KEY } from '@/constant'
import { isSettingHidden, isSettingRendered } from '@/helper/settings'
import { isPWA } from '@/helper/utils'
import { ChevronLeftIcon } from '@heroicons/vue/24/outline'
import { computed, inject, nextTick, onMounted, ref, watch, type Component } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute, useRouter } from 'vue-router'

const props = withDefaults(defineProps<{ category?: SETTINGS_MENU_KEY }>(), {
  category: SETTINGS_MENU_KEY.general,
})

const { t } = useI18n()
const route = useRoute()
const router = useRouter()
const showPageSettings = inject(revealPageSettings)
const customizationOpen = ref(false)
const pageName = computed(() => settingsCategoryRoutes[props.category])
const parent = computed(() => {
  const name = workspacePrimaryRoute(pageName.value)
  return name === pageName.value ? undefined : name
})

const categoryComponents: Record<SETTINGS_MENU_KEY, Component> = {
  [SETTINGS_MENU_KEY.general]: ZashboardSettings,
  [SETTINGS_MENU_KEY.backend]: BackendSettings,
  [SETTINGS_MENU_KEY.proxies]: ProxiesSettings,
  [SETTINGS_MENU_KEY.connections]: ConnectionsSettings,
}

async function revealSetting() {
  const setting = route.query.setting
  if (typeof setting !== 'string') return
  await nextTick()
  const target = document.getElementById(`setting-${setting}`)
  if (target?.closest('.page-settings-content')) await showPageSettings?.()
  if (!target?.getClientRects().length) return
  target.scrollIntoView({ block: 'center' })
  target.focus({ preventScroll: true })
}

async function openSetting(category: SETTINGS_MENU_KEY, setting: string) {
  await router.push({ name: settingsCategoryRoutes[category], query: { setting } })
  await revealSetting()
}

async function refreshPages() {
  const registrations = await navigator.serviceWorker?.getRegistrations()
  await Promise.all((registrations ?? []).map((registration) => registration.unregister()))
  window.location.reload()
}

onMounted(revealSetting)
watch(
  [
    () => props.category,
    () => route.query.setting,
    () => typeof route.query.setting === 'string' && isSettingRendered(route.query.setting),
  ],
  revealSetting,
  { flush: 'post' },
)
</script>
