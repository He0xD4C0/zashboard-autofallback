import { ROUTE_NAME } from '@/constant'
import { getUrlFromBackend } from '@/helper/utils'
import type { Backend } from '@/types'
import type { LocationQuery, RouteLocationRaw } from 'vue-router'

export const isManagedPanel = import.meta.env.VITE_MANAGED_PANEL === '1'

export const managedCoreUrl = new URL('./autofallback/core', window.location.href)
export const managedNodesUrl = new URL('./autofallback/nodes', window.location.href)
export const managedNodesSectionId = 'managed-nodes'
export const managedRulesSectionId = 'managed-rules'
export const managedNodesRoute = { name: 'managed-core', hash: `#${managedNodesSectionId}` }
export const managedRulesRoute = { name: 'managed-core', hash: `#${managedRulesSectionId}` }

const controllerUrl = new URL('./mihomo-api/', window.location.href)
const panelPath = new URL('../', controllerUrl).pathname
export const managedControllerPath = controllerUrl.pathname.slice(0, -1)

const withTrailingSlash = (path: string) => path.replace(/\/?$/, '/')

const backendUrl = (backend?: Omit<Backend, 'uuid'>) => {
  if (backend?.type !== 'clash') return undefined
  try {
    return new URL(getUrlFromBackend(backend))
  } catch {
    return undefined
  }
}

export function normalizeManagedBackend<T extends Omit<Backend, 'uuid'>>(backend: T): T {
  const url = isManagedPanel ? backendUrl(backend) : undefined
  if (url?.origin !== controllerUrl.origin || withTrailingSlash(url.pathname) !== panelPath) {
    return backend
  }
  return { ...backend, secondaryPath: managedControllerPath }
}

export const isSameOriginMihomoBackend = (backend?: Backend) => {
  const url = backendUrl(backend)
  return (
    url?.origin === controllerUrl.origin &&
    withTrailingSlash(url.pathname) === controllerUrl.pathname
  )
}

export const isManagedBackend = (backend?: Backend) =>
  isManagedPanel && isSameOriginMihomoBackend(backend)

export function setupDestination(
  backend: Backend | undefined,
  query: LocationQuery,
): RouteLocationRaw {
  if (query.returnTo === ROUTE_NAME.diagnostics) {
    return {
      name: ROUTE_NAME.diagnostics,
      hash: query.returnHash === '#diagnostics-overview' ? query.returnHash : undefined,
    }
  }
  return { name: isManagedBackend(backend) ? ROUTE_NAME.proxies : ROUTE_NAME.exits }
}
