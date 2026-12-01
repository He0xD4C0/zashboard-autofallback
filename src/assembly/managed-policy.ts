import { isManagedBackend, managedCoreUrl } from '@/helper/managed-core'
import { i18n } from '@/i18n'
import { activeBackend } from '@/store/setup'
import { computed, ref, watch } from 'vue'

const policyUrl = new URL('./autofallback/policy', window.location.href)
const storedAutoFallback = ref<boolean>()
const policySaving = ref(false)
let policyRevision = 0

export const managedPolicyLoadFailed = ref(false)
export const managedPolicyAvailable = computed(() => storedAutoFallback.value !== undefined)
export const managedPolicySaving = computed(() => policySaving.value)
export const managedAutoFallback = computed(() => storedAutoFallback.value ?? true)
export const manualProxySelectionLocked = computed(
  () => isManagedBackend(activeBackend.value) && (managedAutoFallback.value || policySaving.value),
)

async function requestPolicy(password: string, enabled?: boolean) {
  const writing = enabled !== undefined
  const response = await fetch(writing ? policyUrl : managedCoreUrl, {
    method: writing ? 'POST' : 'GET',
    headers: {
      Authorization: `Bearer ${password}`,
      ...(writing ? { 'Content-Type': 'application/json' } : {}),
    },
    body: writing ? JSON.stringify({ autoFallback: enabled }) : undefined,
    cache: 'no-store',
    redirect: 'error',
    signal: AbortSignal.timeout(5000),
  })

  if (response.status === 401) throw new Error(i18n.global.t('unauthorizedTip'))

  const data = await response.json().catch(() => null)
  if (!response.ok || typeof data?.autoFallback !== 'boolean') {
    throw new Error(data?.error || i18n.global.t('managedCoreUnavailable'))
  }
  return data.autoFallback as boolean
}

async function refreshPolicy() {
  const backend = activeBackend.value
  if (!backend || !isManagedBackend(backend) || policySaving.value) return

  const revision = ++policyRevision
  try {
    const enabled = await requestPolicy(backend.password)
    if (revision !== policyRevision || backend !== activeBackend.value) return
    storedAutoFallback.value = enabled
    managedPolicyLoadFailed.value = false
  } catch {
    if (revision === policyRevision && backend === activeBackend.value) {
      managedPolicyLoadFailed.value = true
    }
  }
}

export async function setManagedAutoFallback(enabled: boolean) {
  const backend = activeBackend.value
  if (!backend || !isManagedBackend(backend) || policySaving.value) return

  const revision = ++policyRevision
  policySaving.value = true
  try {
    const confirmed = await requestPolicy(backend.password, enabled)
    if (revision === policyRevision && backend === activeBackend.value) {
      storedAutoFallback.value = confirmed
      managedPolicyLoadFailed.value = false
    }
  } catch (error) {
    if (revision === policyRevision) storedAutoFallback.value = undefined
    throw error
  } finally {
    policySaving.value = false
    if (!managedPolicyAvailable.value) void refreshPolicy()
  }
}

watch(
  activeBackend,
  (backend, _, onCleanup) => {
    ++policyRevision
    storedAutoFallback.value = undefined
    managedPolicyLoadFailed.value = false
    if (!isManagedBackend(backend)) return

    void refreshPolicy()
    const timer = window.setInterval(refreshPolicy, 10000)
    onCleanup(() => window.clearInterval(timer))
  },
  { immediate: true, flush: 'sync' },
)
