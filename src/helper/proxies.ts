import { configs } from '@/assembly/config'
import {
  getProxyGroupChains,
  proxyGroupList,
  proxyMap,
  proxyProviederList,
} from '@/assembly/proxies'
import { GLOBAL, PROXY_TAB_TYPE } from '@/constant'
import { isHiddenGroup } from '@/helper'
import { proxiesTabShow } from '@/store/proxies'
import { groupsInActiveFolder, isProxyFolderModeActive } from '@/store/proxy-folders'
import { displayGlobalByMode, manageHiddenGroup } from '@/store/settings'
import { isEmpty } from 'lodash'
import { computed, ref } from 'vue'
import {
  isProxyNodeSearchMode,
  matchProxySearchKeyword,
  proxyGroupContainsMatchingNode,
  proxyProviderContainsMatchingNode,
  proxySearchKeyword,
} from './proxy-search'

const filterProxyGroups = (groups: string[], respectHiddenGroups = true) => {
  if (!proxySearchKeyword.value) {
    if (!respectHiddenGroups || manageHiddenGroup.value) {
      return groups
    }

    return groups.filter((name) => !isHiddenGroup(name))
  }

  const matchesGroup = isProxyNodeSearchMode.value
    ? proxyGroupContainsMatchingNode
    : (name: string) => matchProxySearchKeyword(name)

  return groups.filter(matchesGroup)
}

const showGlobalChain = computed(
  () => displayGlobalByMode.value && configs.value?.mode.toUpperCase() === GLOBAL,
)

const searchableGroups = computed(() => {
  if (isEmpty(proxyMap.value)) return []
  if (showGlobalChain.value) return getProxyGroupChains(GLOBAL)
  if (displayGlobalByMode.value || !proxyMap.value[GLOBAL]) return proxyGroupList.value
  return [...proxyGroupList.value, GLOBAL]
})

const inActiveFolder = (groups: string[]) => {
  const folder = isProxyFolderModeActive.value && groupsInActiveFolder.value
  return folder ? groups.filter((name) => folder.has(name)) : groups
}

const getRenderProxyProviders = () => {
  const names = proxyProviederList.value.map((provider) => provider.name)

  if (!proxySearchKeyword.value) {
    return names
  }

  const matches = isProxyNodeSearchMode.value
    ? proxyProviderContainsMatchingNode
    : (name: string) => matchProxySearchKeyword(name)

  return names.filter(matches)
}

export const disableProxiesPageScroll = ref(false)

export const renderProxyGroups = computed(() =>
  filterProxyGroups(searchableGroups.value, !showGlobalChain.value),
)

export const renderProxyProviders = computed(getRenderProxyProviders)

export const renderProxiesPageItems = computed(() => {
  if (proxiesTabShow.value === PROXY_TAB_TYPE.PROVIDER) {
    return renderProxyProviders.value
  }

  return inActiveFolder(renderProxyGroups.value)
})

export const proxySearchTotal = computed(() =>
  proxiesTabShow.value === PROXY_TAB_TYPE.PROVIDER
    ? proxyProviederList.value.length
    : inActiveFolder(searchableGroups.value).length,
)
