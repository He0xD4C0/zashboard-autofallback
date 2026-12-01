import { routeLabel, settingsCategoryRoutes } from '@/config/workspace-navigation'
import { ROUTE_NAME, SETTINGS_MENU_KEY } from '@/constant'
import { resolvePageTransition } from '@/helper/page-transition'
import { i18n } from '@/i18n'
import { language } from '@/store/settings'
import { activeBackend } from '@/store/setup'
import ConnectionsPage from '@/views/ConnectionsPage.vue'
import DiagnosticsPage from '@/views/DiagnosticsPage.vue'
import ExitsPage from '@/views/ExitsPage.vue'
import HomePage from '@/views/HomePage.vue'
import LogsPage from '@/views/LogsPage.vue'
import OverviewPage from '@/views/OverviewPage.vue'
import ProxiesPage from '@/views/ProxiesPage.vue'
import RulesPage from '@/views/RulesPage.vue'
import SettingsPage from '@/views/SettingsPage.vue'
import SetupPage from '@/views/SetupPage.vue'
import { useTitle } from '@vueuse/core'
import { watch } from 'vue'
import { createRouter, createWebHashHistory, type RouteRecordRaw } from 'vue-router'

const workspace: RouteRecordRaw[] = [
  { path: 'monitor/diagnostics', name: ROUTE_NAME.diagnostics, component: DiagnosticsPage },
  { path: 'monitor/overview', name: ROUTE_NAME.overview, component: OverviewPage },
  { path: 'monitor/connections', name: ROUTE_NAME.connections, component: ConnectionsPage },
  {
    path: 'monitor/connections/preferences',
    name: ROUTE_NAME.connectionPreferences,
    component: SettingsPage,
    props: { category: SETTINGS_MENU_KEY.connections },
  },
  { path: 'monitor/logs', name: ROUTE_NAME.logs, component: LogsPage },
  { path: 'traffic/proxies', name: ROUTE_NAME.proxies, component: ProxiesPage },
  { path: 'traffic/exits', name: ROUTE_NAME.exits, component: ExitsPage },
  {
    path: 'traffic/exits/preferences',
    name: ROUTE_NAME.exitPreferences,
    component: SettingsPage,
    props: { category: SETTINGS_MENU_KEY.proxies },
  },
  {
    path: 'traffic/subscriptions',
    name: ROUTE_NAME.subscriptions,
    component: () => import('@/views/SubscriptionsPage.vue'),
  },
  { path: 'traffic/rules', name: ROUTE_NAME.rules, component: RulesPage },
  {
    path: 'traffic/rules/manage',
    name: ROUTE_NAME.rulesManagement,
    component: () => import('@/views/RulesManagementPage.vue'),
  },
  {
    path: 'system/core',
    name: ROUTE_NAME.managedCore,
    component: () => import('@/views/ManagedCorePage.vue'),
  },
  {
    path: 'system/network',
    name: ROUTE_NAME.networkSettings,
    component: SettingsPage,
    props: { category: SETTINGS_MENU_KEY.backend },
  },
  { path: 'system/settings', name: ROUTE_NAME.settings, component: SettingsPage },
]

const legacy: RouteRecordRaw[] = [
  ['/setup', ROUTE_NAME.setup],
  ['/diagnostics', ROUTE_NAME.diagnostics],
  ['/overview', ROUTE_NAME.overview],
  ['/connections', ROUTE_NAME.connections],
  ['/logs', ROUTE_NAME.logs],
  ['/proxies', ROUTE_NAME.proxies],
  ['/exits', ROUTE_NAME.exits],
  ['/rules', ROUTE_NAME.rules],
  ['/core', ROUTE_NAME.managedCore],
  ['/settings', ROUTE_NAME.settings],
].map(([path, name]) => ({
  path,
  redirect: (to) => ({ name, query: to.query, hash: to.hash }),
}))

const landing = { name: ROUTE_NAME.diagnostics }

const router = createRouter({
  history: createWebHashHistory(import.meta.env.BASE_URL),
  routes: [
    { path: '/', component: HomePage, redirect: landing, children: workspace },
    { path: '/login', name: ROUTE_NAME.setup, component: SetupPage },
    ...legacy,
    { path: '/:catchAll(.*)', redirect: landing },
  ],
})

const title = useTitle('Zashboard')
const setPageTitle = () => {
  const name = router.currentRoute.value.name as ROUTE_NAME | undefined
  title.value = name ? `${i18n.global.t(routeLabel(name))} · Zashboard` : 'Zashboard'
}

router.beforeEach((to, from) => {
  if (to.name === ROUTE_NAME.managedCore) {
    if (to.hash === '#managed-rules') return { name: ROUTE_NAME.rulesManagement, query: to.query }
    if (to.hash === '#managed-nodes') return { name: ROUTE_NAME.proxies, query: to.query }
  }

  if (to.name === ROUTE_NAME.settings) {
    const section = to.query.section ?? to.query.scrollTo
    if (section === 'overviewSettings') {
      return { name: ROUTE_NAME.diagnostics, hash: '#diagnostics-overview' }
    }
    if (typeof section === 'string' && Object.hasOwn(settingsCategoryRoutes, section)) {
      const name = settingsCategoryRoutes[section as SETTINGS_MENU_KEY]
      return { name, query: { setting: to.query.setting }, hash: to.hash }
    }
  }

  if (!activeBackend.value && to.name !== ROUTE_NAME.setup) {
    return {
      name: ROUTE_NAME.setup,
      query: {
        returnTo: typeof to.name === 'string' ? to.name : undefined,
        returnHash: to.hash || undefined,
        returnSetting: typeof to.query.setting === 'string' ? to.query.setting : undefined,
      },
    }
  }

  if (to.name === ROUTE_NAME.setup && Object.keys(to.query).some((key) =>
    !['returnTo', 'returnHash', 'returnSetting'].includes(key),
  )) {
    return {
      name: ROUTE_NAME.setup,
      query: {
        returnTo: to.query.returnTo,
        returnHash: to.query.returnHash,
        returnSetting: to.query.returnSetting,
      },
      replace: true,
    }
  }

  resolvePageTransition(to, from)
})

router.afterEach(setPageTitle)
watch(language, setPageTitle)

export default router
