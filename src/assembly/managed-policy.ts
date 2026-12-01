import { reauthenticateLocalBackend } from '@/helper/local-sign-in'
import { isManagedBackend, managedCoreUrl } from '@/helper/managed-core'
import { i18n } from '@/i18n'
import { activeBackend } from '@/store/setup'
import type { Backend } from '@/types'
import type { ManagedRevision } from '@/types/managed-panel'
import { computed, ref, watch } from 'vue'

const policyUrl = new URL('./autofallback/policy', window.location.href)
const storedAutoFallback = ref<boolean>()
const panelRouting = ref(false)
const policySaving = ref(false)
let policyRevision = 0

export const managedPolicyLoadFailed = ref(false)
export const managedPolicyAvailable = computed(() => storedAutoFallback.value !== undefined)
export const managedPolicySaving = computed(() => policySaving.value)
export const managedAutoFallback = computed(() => storedAutoFallback.value ?? true)
export const panelOwnsRouting = computed(() => panelRouting.value)
export const manualProxySelectionLocked = computed(
  () =>
    isManagedBackend(activeBackend.value) &&
    (panelOwnsRouting.value || managedAutoFallback.value || policySaving.value),
)

async function requestPolicy(backend: Backend, enabled?: boolean) {
  const writing = enabled !== undefined
  const response = await fetch(writing ? policyUrl : managedCoreUrl, {
    method: writing ? 'POST' : 'GET',
    headers: {
      Authorization: `Bearer ${backend.password}`,
      ...(writing ? { 'Content-Type': 'application/json' } : {}),
    },
    body: writing ? JSON.stringify({ autoFallback: enabled }) : undefined,
    cache: 'no-store',
    redirect: 'error',
    signal: AbortSignal.timeout(5000),
  })

  if (response.status === 401) {
    await reauthenticateLocalBackend(backend)
    throw new Error(i18n.global.t('unauthorizedTip'))
  }

  const data = await response.json().catch(() => null)
  if (!response.ok || typeof data?.autoFallback !== 'boolean') {
    throw new Error(data?.error || i18n.global.t('managedCoreUnavailable'))
  }
  return data as { autoFallback: boolean } & Partial<ManagedRevision>
}

async function refreshPolicy() {
  const backend = activeBackend.value
  if (!backend || !isManagedBackend(backend) || policySaving.value) return

  const revision = ++policyRevision
  try {
    const policy = await requestPolicy(backend)
    if (revision !== policyRevision || backend !== activeBackend.value) return
    panelRouting.value =
      Number.isInteger(policy.revision) && Number.isInteger(policy.activeRevision)
    storedAutoFallback.value = policy.autoFallback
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
    const confirmed = await requestPolicy(backend, enabled)
    if (revision === policyRevision && backend === activeBackend.value) {
      storedAutoFallback.value = confirmed.autoFallback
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
    panelRouting.value = false
    managedPolicyLoadFailed.value = false
    if (!isManagedBackend(backend)) return

    void refreshPolicy()
    const timer = window.setInterval(refreshPolicy, 10000)
    onCleanup(() => window.clearInterval(timer))
  },
  { immediate: true, flush: 'sync' },
)
