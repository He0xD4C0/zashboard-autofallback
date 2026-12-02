import { startBackendSession } from '@/assembly/session'
import { reauthenticateLocalBackend } from '@/helper/local-sign-in'
import { managedCoreUrl } from '@/helper/managed-core'
import { i18n } from '@/i18n'
import { activeBackend } from '@/store/setup'
import type { ManagedRevision } from '@/types/managed-panel'
import { useIntervalFn } from '@vueuse/core'
import {
  computed,
  onActivated,
  onDeactivated,
  onMounted,
  reactive,
  ref,
  shallowRef,
  watch,
} from 'vue'

const emptyErrors = { lifecycle: '', publish: '', subscriptions: '', rules: '' }
type Operation = keyof typeof emptyErrors
type Job = { id: string; operation: Operation }
type CoreState = Partial<ManagedRevision> & {
  status: 'running' | 'stopped' | 'starting' | 'stopping' | 'failed'
  current: string | null
  previous: string | null
  message: string
  busy: boolean
  job?: { status: 'running' | 'ok' | 'failed'; message: string }
}

class RequestError extends Error {
  constructor(
    readonly status: number,
    message: string,
    readonly response?: unknown,
  ) {
    super(message)
  }
}

const t = i18n.global.t
const state = shallowRef<CoreState>()
const loading = ref(false)
const readError = ref('')
const operationErrors = reactive({ ...emptyErrors })
const lifecycleError = computed(() => operationErrors.lifecycle)
const posting = ref<Operation>()
const job = shallowRef<Job>()
const working = computed(() => posting.value ?? job.value?.operation)
const busy = computed(() => Boolean(working.value || state.value?.busy))
let reading: Promise<void> | undefined
let jobTimer: number | undefined

watch(
  activeBackend,
  () => {
    window.clearTimeout(jobTimer)
    reading = undefined
    state.value = undefined
    loading.value = false
    readError.value = ''
    Object.assign(operationErrors, emptyErrors)
    posting.value = undefined
    job.value = undefined
  },
  { flush: 'sync' },
)

export const managedErrorMessage = (cause: unknown) =>
  cause instanceof RequestError ? cause.message : t('managedCoreUnavailable')

export const managedErrorResponse = (cause: unknown) =>
  cause instanceof RequestError ? cause.response : undefined

export async function requestManaged<T>(url: URL, body?: object, timeout = 5000): Promise<T> {
  const backend = activeBackend.value
  if (!backend) throw new RequestError(401, t('unauthorizedTip'))
  const response = await fetch(url, {
    method: body ? 'POST' : 'GET',
    headers: {
      Authorization: `Bearer ${backend.password}`,
      ...(body ? { 'Content-Type': 'application/json' } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
    cache: 'no-store',
    redirect: 'error',
    signal: AbortSignal.timeout(timeout),
  })
  if (response.status === 401) {
    await reauthenticateLocalBackend(backend)
    throw new RequestError(401, t('unauthorizedTip'))
  }
  if (response.status === 204 && body && backend === activeBackend.value) return {} as T
  const data = await response.json().catch(() => null)
  if (backend !== activeBackend.value) throw new RequestError(401, t('unauthorizedTip'))
  if (!response.ok || !data) {
    throw new RequestError(response.status, data?.error || t('managedCoreUnavailable'), data)
  }
  return data as T
}

async function readCore() {
  const backend = activeBackend.value
  if (!backend) return
  const currentJob = job.value
  const url = new URL(managedCoreUrl)
  if (currentJob) url.searchParams.set('job', currentJob.id)
  loading.value = true
  try {
    const next = await requestManaged<CoreState>(url)
    if (backend !== activeBackend.value) return
    const previous = state.value
    state.value = next
    readError.value = ''
    if (previous && previous.status !== 'running' && next.status === 'running') {
      void startBackendSession()
    }
    if (currentJob && job.value === currentJob && next.job && next.job.status !== 'running') {
      if (next.job.status === 'failed') {
        operationErrors[currentJob.operation] = next.job.message || t('managedCoreUnavailable')
      }
      job.value = undefined
    }
  } catch (cause) {
    if (backend !== activeBackend.value) return
    if (
      currentJob &&
      job.value === currentJob &&
      cause instanceof RequestError &&
      cause.status === 404
    ) {
      operationErrors[currentJob.operation] = managedErrorMessage(cause)
      job.value = undefined
    } else {
      readError.value = managedErrorMessage(cause)
    }
  } finally {
    if (backend === activeBackend.value) loading.value = false
  }
}

function refreshCore() {
  if (!reading) {
    const request = readCore().finally(() => {
      if (reading === request) reading = undefined
    })
    reading = request
  }
  return reading
}

async function pollJob(currentJob: Job) {
  await refreshCore()
  if (job.value === currentJob) {
    jobTimer = window.setTimeout(() => {
      void pollJob(currentJob)
    }, 1500)
  }
}

export async function submitManaged(operation: Operation, url: URL, body: object) {
  const backend = activeBackend.value
  if (busy.value || readError.value || !state.value || !backend) return false
  operationErrors[operation] = ''
  posting.value = operation
  try {
    const result = await requestManaged<{ job: string | null }>(url, body)
    if (backend !== activeBackend.value) return false
    if (result.job) {
      const currentJob = { id: result.job, operation }
      job.value = currentJob
      void pollJob(currentJob)
    } else {
      await refreshCore()
    }
    return true
  } catch (cause) {
    if (backend === activeBackend.value) {
      operationErrors[operation] = managedErrorMessage(cause)
      if (cause instanceof RequestError && cause.status === 409) await refreshCore()
    }
    return false
  } finally {
    if (backend === activeBackend.value) posting.value = undefined
  }
}

export function useManagedCore() {
  const visible = ref(false)
  const activate = () => {
    if (visible.value) return
    visible.value = true
    void refreshCore()
  }
  onMounted(activate)
  onActivated(activate)
  onDeactivated(() => {
    visible.value = false
  })
  useIntervalFn(() => {
    if (visible.value && !job.value && state.value) void refreshCore()
  }, 1500)

  return {
    state,
    loading,
    readError,
    lifecycleError,
    operationErrors,
    busy,
    working,
    visible,
    refreshCore,
  }
}
