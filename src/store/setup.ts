import { useStorage } from '@/composables/use-storage'
import {
  getLocalMihomoBackend,
  isSameOriginMihomoBackend,
  normalizeManagedBackend,
} from '@/helper/managed-core'
import type { Backend } from '@/types'
import { StorageSerializers } from '@vueuse/core'
import { v4 as uuid } from 'uuid'
import { computed } from 'vue'

type Credential = { uuid: string; password: string | null }

const credential = useStorage<Credential | null>('setup/local-credential', null, undefined, {
  serializer: StorageSerializers.object,
  flush: 'sync',
})

function migrateSavedBackend() {
  try {
    const parsed: unknown = JSON.parse(localStorage.getItem('setup/api-list') ?? '[]')
    const previousId = localStorage.getItem('setup/active-uuid')
    const sameOrigin = Array.isArray(parsed) ? parsed.filter((item): item is Backend => {
      if (!item || typeof item.uuid !== 'string' || typeof item.password !== 'string' ||
        (item.type && item.type !== 'clash')) return false
      return isSameOriginMihomoBackend(normalizeManagedBackend({ ...item, type: 'clash' }))
    }) : []
    const local = sameOrigin.find((item) => item.uuid === previousId) ?? sameOrigin[0]
    if (!credential.value && local) {
      credential.value = { uuid: local.uuid, password: local.password }
    }
    localStorage.removeItem('setup/api-list')
    localStorage.removeItem('setup/active-uuid')
  } catch {
    // A malformed or unavailable browser store must not prevent a new sign-in.
  }
}

migrateSavedBackend()

export const activeBackend = computed<Backend | undefined>(() => {
  const saved = credential.value
  if (!saved || typeof saved.uuid !== 'string' || typeof saved.password !== 'string') return undefined
  return { ...getLocalMihomoBackend(saved.password), uuid: saved.uuid }
})
export const activeUuid = computed(() => activeBackend.value?.uuid ?? '')

export function signInToLocalCore(password: string) {
  const previousId = credential.value?.uuid
  const id = typeof previousId === 'string' && previousId ? previousId : uuid()
  credential.value = { uuid: id, password }
  return id
}

export function clearLocalCredential() {
  if (credential.value) credential.value = { ...credential.value, password: null }
}
