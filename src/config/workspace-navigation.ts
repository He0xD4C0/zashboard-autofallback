import { ROUTE_NAME, SETTINGS_MENU_KEY } from '@/constant'

export const workspaceNavigationGroups = [
  {
    label: 'workspaceMonitor',
    routes: [ROUTE_NAME.diagnostics, ROUTE_NAME.overview, ROUTE_NAME.connections, ROUTE_NAME.logs],
  },
  {
    label: 'workspaceTraffic',
    routes: [
      ROUTE_NAME.proxies,
      ROUTE_NAME.exits,
      ROUTE_NAME.subscriptions,
      ROUTE_NAME.rules,
      ROUTE_NAME.rulesManagement,
    ],
  },
  {
    label: 'workspaceSystem',
    routes: [ROUTE_NAME.managedCore, ROUTE_NAME.networkSettings, ROUTE_NAME.settings],
  },
]

export const workspacePrimaryRoute = (name: ROUTE_NAME) => {
  if (name === ROUTE_NAME.exitPreferences) return ROUTE_NAME.exits
  if (name === ROUTE_NAME.connectionPreferences) return ROUTE_NAME.connections
  return name
}

export const routeLabel = (name: ROUTE_NAME) => {
  if (name === ROUTE_NAME.managedCore) return 'managedCore'
  if (name === ROUTE_NAME.setup) return 'signIn'
  if (name === ROUTE_NAME.rules) return 'runtimeRules'
  if (name === ROUTE_NAME.settings) return 'applicationSettings'
  return name
}

export const settingsCategoryRoutes: Record<SETTINGS_MENU_KEY, ROUTE_NAME> = {
  [SETTINGS_MENU_KEY.general]: ROUTE_NAME.settings,
  [SETTINGS_MENU_KEY.backend]: ROUTE_NAME.networkSettings,
  [SETTINGS_MENU_KEY.proxies]: ROUTE_NAME.exitPreferences,
  [SETTINGS_MENU_KEY.connections]: ROUTE_NAME.connectionPreferences,
}
