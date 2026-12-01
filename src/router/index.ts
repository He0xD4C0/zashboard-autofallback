import { ROUTE_NAME } from '@/constant'
import { isManagedBackend, isManagedPanel } from '@/helper/managed-core'
import { resolvePageTransition } from '@/helper/page-transition'
import { getLabelFromBackend } from '@/helper/utils'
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
import { createRouter, createWebHashHistory } from 'vue-router'

const childrenRouter = [
  {
    path: 'diagnostics',
    name: ROUTE_NAME.diagnostics,
    component: DiagnosticsPage,
  },
  {
    path: 'proxies',
    name: ROUTE_NAME.proxies,
    component: ProxiesPage,
  },
  {
    path: 'exits',
    name: ROUTE_NAME.exits,
    component: ExitsPage,
  },
  {
    path: 'overview',
    name: ROUTE_NAME.overview,
    component: OverviewPage,
  },
  {
    path: 'connections',
    name: ROUTE_NAME.connections,
    component: ConnectionsPage,
  },
  {
    path: 'logs',
    name: ROUTE_NAME.logs,
    component: LogsPage,
  },
  {
    path: 'rules',
    name: ROUTE_NAME.rules,
    component: RulesPage,
  },
  {
    path: 'settings',
    name: ROUTE_NAME.settings,
    component: SettingsPage,
  },
  ...(isManagedPanel
    ? [
        {
          path: 'core',
          name: 'managed-core',
          component: () => import('@/views/ManagedCorePage.vue'),
        },
      ]
    : []),
]

const defaultPage = () => ({
  name:
    isManagedPanel && (!activeBackend.value || isManagedBackend(activeBackend.value))
      ? ROUTE_NAME.proxies
      : ROUTE_NAME.exits,
})

const router = createRouter({
  history: createWebHashHistory(import.meta.env.BASE_URL),
  routes: [
    {
      path: '/',
      redirect: defaultPage,
      component: HomePage,
      children: childrenRouter,
    },
    {
      path: '/setup',
      name: ROUTE_NAME.setup,
      component: SetupPage,
    },
    {
      path: '/:catchAll(.*)',
      redirect: defaultPage,
    },
  ],
})

const title = useTitle('zashboard')
const setTitleByName = (name: string | symbol | undefined) => {
  if (typeof name === 'string' && activeBackend.value) {
    title.value = `${getLabelFromBackend(activeBackend.value)} | ${i18n.global.t(name === 'managed-core' ? 'managedCore' : name)}`
  } else {
    title.value = 'zashboard'
  }
}

router.beforeEach((to, from) => {
  if (!isManagedPanel && to.name === ROUTE_NAME.proxies) {
    return { name: ROUTE_NAME.exits, query: to.query, hash: to.hash }
  }
  if (
    to.name === ROUTE_NAME.settings &&
    (to.query.section === 'overviewSettings' || to.query.scrollTo === 'overviewSettings')
  ) {
    return { name: ROUTE_NAME.diagnostics, hash: '#diagnostics-overview' }
  }
  resolvePageTransition(to, from)

  if (!activeBackend.value && to.name !== ROUTE_NAME.setup && to.name !== 'managed-core') {
    return {
      name: ROUTE_NAME.setup,
      query: {
        ...to.query,
        ...(to.name === ROUTE_NAME.diagnostics && {
          returnTo: ROUTE_NAME.diagnostics,
          ...(to.hash === '#diagnostics-overview' && { returnHash: to.hash }),
        }),
      },
    }
  }
})

router.afterEach((to) => {
  setTitleByName(to.name)
})

watch([language, activeBackend], () => {
  setTimeout(() => {
    setTitleByName(router.currentRoute.value.name)
  })
})

export default router
