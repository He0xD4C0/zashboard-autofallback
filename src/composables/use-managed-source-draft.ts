import { managedCoreUrl } from '@/helper/managed-core'
import { activeBackend } from '@/store/setup'
import type {
  ManagedRulesState,
  ManagedSourceKind,
  ManagedSourceState,
} from '@/types/managed-panel'
import { useIntervalFn } from '@vueuse/core'
import { computed, ref, shallowRef, watch } from 'vue'
import {
  managedErrorMessage,
  requestManaged,
  submitManaged,
  useManagedCore,
} from './use-managed-core'

type SourceState = { subscriptions: ManagedSourceState; rules: ManagedRulesState }

export function useManagedSourceDraft<Kind extends ManagedSourceKind>(kind: Kind) {
  const core = useManagedCore()
  const url = new URL(kind, managedCoreUrl)
  const source = shallowRef<SourceState[Kind]>()
  const sourceError = ref('')
  let pending: Promise<void> | undefined
  let nextRefresh = 0

  async function readSource() {
    const backend = activeBackend.value
    if (!backend) return
    try {
      const next = await requestManaged<SourceState[Kind]>(url)
      if (backend !== activeBackend.value) return
      if (
        !Number.isInteger(next.revision) ||
        !Number.isInteger(next.activeRevision) ||
        !Array.isArray(next.groups) ||
        (kind === 'rules' && !('localRules' in next && Array.isArray(next.localRules)))
      ) {
        throw new Error('Invalid revision response')
      }
      source.value = next
      sourceError.value = ''
    } catch (cause) {
      if (backend === activeBackend.value) sourceError.value = managedErrorMessage(cause)
    } finally {
      nextRefresh = Date.now() + 8000
    }
  }

  function reload() {
    if (!pending) {
      pending = readSource().finally(() => {
        pending = undefined
      })
    }
    return pending
  }

  const revision = computed(() =>
    sourceError.value || core.readError.value ? undefined : source.value?.revision,
  )
  const disabled = computed(
    () => core.busy.value || revision.value === undefined || !core.state.value,
  )
  const canApply = computed(
    () =>
      !disabled.value &&
      core.state.value?.status === 'running' &&
      core.state.value.revision === revision.value,
  )
  const draftError = computed(() => core.operationErrors[kind] || core.operationErrors.publish)

  async function mutate(change: object) {
    if (disabled.value || revision.value === undefined) return false
    const result = await submitManaged(kind, url, { ...change, revision: revision.value })
    if (pending) await pending
    await reload()
    return result
  }

  async function apply(previewId?: string, expectedRevision?: number) {
    if (!canApply.value || (expectedRevision !== undefined && revision.value !== expectedRevision)) return false
    return submitManaged('publish', managedCoreUrl, { action: 'apply', revision: revision.value, previewId })
  }

  watch(
    [core.visible, () => core.state.value?.revision, () => core.state.value?.activeRevision],
    () => {
      if (core.visible.value) void reload()
    },
  )
  useIntervalFn(() => {
    if (core.visible.value && Date.now() >= nextRefresh) void reload()
  }, 1500)

  return {
    ...core,
    url,
    source,
    sourceError,
    draftError,
    disabled,
    canApply,
    mutate,
    apply,
    reload,
  }
}
