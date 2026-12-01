import { ROUTE_NAME } from '@/constant'
import { getUrlFromBackend } from '@/helper/utils'
import type { Backend } from '@/types'
import type { LocationQuery, RouteLocationRaw } from 'vue-router'

export const managedCoreUrl = new URL('./autofallback/core', window.location.href)
export const managedNodesUrl = new URL('./autofallback/nodes', window.location.href)

const controllerUrl = new URL('./mihomo-api/', window.location.href)
const panelPath = new URL('../', controllerUrl).pathname
export const managedControllerPath = controllerUrl.pathname.slice(0, -1)

export function getLocalMihomoBackend(password: string): Omit<Backend, 'uuid'> {
  return {
    type: 'clash',
    protocol: controllerUrl.protocol === 'https:' ? 'https' : 'http',
    host: controllerUrl.hostname,
    port: controllerUrl.port || (controllerUrl.protocol === 'https:' ? '443' : '80'),
    secondaryPath: managedControllerPath,
    password,
    label: '',
  }
}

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
  const url = backendUrl(backend)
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

export const isManagedBackend = isSameOriginMihomoBackend

export function setupDestination(
  query: LocationQuery,
): RouteLocationRaw {
  if (typeof query.returnTo === 'string' && query.returnTo !== ROUTE_NAME.setup &&
    (query.returnTo === 'managed-core' || Object.values(ROUTE_NAME).some((name) => name === query.returnTo))) {
    return {
      name: query.returnTo,
      hash: typeof query.returnHash === 'string' && query.returnHash.startsWith('#') ? query.returnHash : undefined,
      query: typeof query.returnSetting === 'string' ? { setting: query.returnSetting } : undefined,
    }
  }
  return { name: ROUTE_NAME.diagnostics }
}
