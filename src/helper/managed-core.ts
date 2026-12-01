import { getUrlFromBackend } from '@/helper/utils'
import type { Backend } from '@/types'

export const isManagedPanel = import.meta.env.VITE_MANAGED_PANEL === '1'

export const managedCoreUrl = new URL('./autofallback/core', window.location.href)
export const managedNodesUrl = new URL('./autofallback/nodes', window.location.href)
export const managedNodesSectionId = 'managed-nodes'
export const managedRulesSectionId = 'managed-rules'
export const managedNodesRoute = { name: 'managed-core', hash: `#${managedNodesSectionId}` }
export const managedRulesRoute = { name: 'managed-core', hash: `#${managedRulesSectionId}` }

const controllerUrl = new URL('./mihomo-api/', window.location.href)

export const isSameOriginMihomoBackend = (backend?: Backend) => {
  if (backend?.type !== 'clash') return false
  try {
    const url = new URL(getUrlFromBackend(backend))
    return (
      url.origin === controllerUrl.origin &&
      url.pathname.replace(/\/?$/, '/') === controllerUrl.pathname
    )
  } catch {
    return false
  }
}

export const isManagedBackend = (backend?: Backend) =>
  isManagedPanel && isSameOriginMihomoBackend(backend)
