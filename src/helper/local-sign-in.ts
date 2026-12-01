import { ROUTE_NAME } from '@/constant'
import { activeBackend, clearLocalCredential } from '@/store/setup'
import type { Backend } from '@/types'

export function returnToLocalSignIn() {
  return reauthenticateLocalBackend(activeBackend.value)
}

export async function reauthenticateLocalBackend(backend: Backend | undefined) {
  if (!backend || activeBackend.value !== backend) return
  const { default: router } = await import('@/router')
  if (activeBackend.value !== backend) return

  const current = router.currentRoute.value
  const { name, hash, query } = current.name
    ? current
    : router.resolve(router.options.history.location)
  clearLocalCredential()
  if (name === ROUTE_NAME.setup) return

  return router.replace({
    name: ROUTE_NAME.setup,
    query:
      name === ROUTE_NAME.managedCore && query.returnTo
        ? {
            returnTo: query.returnTo,
            returnHash: query.returnHash,
            returnSetting:
              typeof query.returnSetting === 'string' ? query.returnSetting : undefined,
          }
        : {
            returnTo: typeof name === 'string' ? name : undefined,
            returnHash: hash || undefined,
            returnSetting: typeof query.setting === 'string' ? query.setting : undefined,
          },
  })
}
