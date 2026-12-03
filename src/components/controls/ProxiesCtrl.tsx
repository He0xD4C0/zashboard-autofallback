import { can } from '@/assembly/backend'
import { configs, updateConfigs } from '@/assembly/config'
import {
  allProxiesLatencyTest,
  fetchProxies,
  hasSmartGroup,
  proxyGroupList,
  proxyProviederList,
  updateProxyProvider,
} from '@/assembly/proxies'
import { useCtrlsBar } from '@/composables/use-ctrls-bar'
import { PROXY_SORT_TYPE, PROXY_TAB_TYPE, ROUTE_NAME } from '@/constant'
import { proxySearchTotal, renderProxiesPageItems } from '@/helper/proxies'
import {
  isProxyNodeSearchMode,
  proxySearchKeyword,
  toggleProxySearchMode,
} from '@/helper/proxy-search'
import { getMinCardWidth } from '@/helper/utils'
import { proxiesFilter, proxiesTabShow } from '@/store/proxies'
import { isProxyFolderModeActive } from '@/store/proxy-folders'
import {
  automaticDisconnection,
  collapseGroupMap,
  disableProxiesPageTextSelect,
  displayFinalOutbound,
  groupProxiesByProvider,
  hideUnavailableProxies,
  manageHiddenGroup,
  minProxyCardWidth,
  proxyCardSize,
  proxySortType,
  twoColumnProxyGroup,
  useSmartGroupSort,
} from '@/store/settings'
import {
  ArrowPathIcon,
  BoltIcon,
  ChevronDownIcon,
  ChevronUpIcon,
  GlobeAltIcon,
  RectangleGroupIcon,
  RectangleStackIcon,
} from '@heroicons/vue/24/outline'
import { every } from 'lodash'
import { computed, defineComponent, ref, useId } from 'vue'
import { useI18n } from 'vue-i18n'
import { RouterLink } from 'vue-router'
import CtrlsBar from '../common/CtrlsBar.vue'
import FilterResultStatus from '../common/FilterResultStatus.vue'
import SegmentedControl from '../common/SegmentedControl.vue'
import SelectInput from '../common/SelectInput.vue'
import TextInput from '../common/TextInput.vue'
import DaeEntryModal from '../proxies/DaeEntryModal.vue'
import PageSettings from '../sidebar/PageSettings.vue'

export default defineComponent({
  name: 'ProxiesCtrl',
  setup() {
    const { t } = useI18n()
    const isUpgrading = ref(false)
    const isAllLatencyTesting = ref(false)
    const entryManagerModel = ref(false)
    const cardWidthId = useId()
    const searchId = useId()
    const { isLargeCtrlsBar } = useCtrlsBar()
    const handlerClickUpdateAllProviders = async () => {
      if (isUpgrading.value) return
      isUpgrading.value = true
      try {
        await Promise.all(
          proxyProviederList.value.map((provider) => updateProxyProvider(provider.name)),
        )
        await fetchProxies()
        isUpgrading.value = false
      } catch {
        await fetchProxies()
        isUpgrading.value = false
      }
    }

    const hasProviders = computed(() => {
      return proxyProviederList.value.length > 0
    })

    const foldersUiVisible = computed(
      () => isProxyFolderModeActive.value && proxiesTabShow.value === PROXY_TAB_TYPE.PROXIES,
    )

    const defaultModes = ['direct', 'rule', 'global']
    const modeList = computed(() => {
      return configs.value?.['mode-list'] || configs.value?.['modes'] || defaultModes
    })
    const needTranslateModes = computed(() => {
      return every(modeList.value, (mode) => defaultModes.includes(mode.toLowerCase()))
    })

    const handlerModeChange = (mode: string) => {
      updateConfigs({ mode })
    }

    const handlerClickLatencyTestAll = async () => {
      if (isAllLatencyTesting.value) return
      isAllLatencyTesting.value = true
      try {
        await allProxiesLatencyTest()
        isAllLatencyTesting.value = false
      } catch {
        isAllLatencyTesting.value = false
      }
    }

    const hasNotCollapsed = computed(() => {
      return renderProxiesPageItems.value.some((name) => collapseGroupMap.value[name])
    })

    const handlerClickToggleCollapse = () => {
      collapseGroupMap.value = Object.fromEntries(
        renderProxiesPageItems.value.map((name) => [name, !hasNotCollapsed.value]),
      )
    }

    const handlerResetProxyCardWidth = () => {
      minProxyCardWidth.value = getMinCardWidth(proxyCardSize.value)
    }

    const tabsWithNumbers = computed(() => {
      return Object.values(PROXY_TAB_TYPE).map((type) => {
        return {
          type,
          count:
            type === PROXY_TAB_TYPE.PROXIES
              ? proxyGroupList.value.length
              : proxyProviederList.value.length,
        }
      })
    })
    return () => {
      const tabs = (
        <SegmentedControl
          modelValue={proxiesTabShow.value}
          onUpdate:modelValue={(value) => (proxiesTabShow.value = value as PROXY_TAB_TYPE)}
          options={tabsWithNumbers.value.map(({ type, count }) => ({
            value: type,
            label: t(type),
            count,
          }))}
        />
      )
      const manageEntriesIcon = (can('entryManage') || can('groupConfigPatch')) && (
        <>
          <button
            class="btn btn-circle btn-sm"
            title={t('daeEntries')}
            onClick={() => (entryManagerModel.value = true)}
          >
            <RectangleStackIcon class="h-4 w-4" />
          </button>
          <DaeEntryModal v-model={entryManagerModel.value} />
        </>
      )
      const upgradeAllIcon = proxiesTabShow.value === PROXY_TAB_TYPE.PROVIDER &&
        can('proxyProviderUpdate') && (
          <button
            class="btn btn-circle btn-sm"
            onClick={handlerClickUpdateAllProviders}
          >
            <ArrowPathIcon class={['h-4 w-4', isUpgrading.value && 'animate-spin']} />
          </button>
        )
      const modeSelect = configs.value && can('configPatch') && (
        <SelectInput
          class={['select select-sm', isLargeCtrlsBar.value ? 'min-w-40' : 'min-w-24']}
          modelValue={configs.value.mode}
          onUpdate:modelValue={(value) => (configs.value!.mode = value as string)}
          onChange={(value) => handlerModeChange(value as string)}
          options={modeList.value.map((value) => ({
            value,
            label: needTranslateModes.value ? t(value.toLowerCase()) : value,
          }))}
        />
      )
      const latencyTestAll = can('latencyTest') && (
        <button
          class="btn btn-circle btn-sm"
          onClick={handlerClickLatencyTestAll}
        >
          {isAllLatencyTesting.value ? (
            <span class="loading loading-spinner loading-sm"></span>
          ) : (
            <BoltIcon class="h-4 w-4" />
          )}
        </button>
      )

      const toggleCollapseAll = (
        <button
          class={[
            'btn btn-circle btn-sm',
            twoColumnProxyGroup.value &&
              proxiesTabShow.value === PROXY_TAB_TYPE.PROXIES &&
              'max-sm:hidden',
          ]}
          onClick={handlerClickToggleCollapse}
        >
          {hasNotCollapsed.value ? (
            <ChevronUpIcon class="h-4 w-4" />
          ) : (
            <ChevronDownIcon class="h-4 w-4" />
          )}
        </button>
      )

      const searchPlaceholder = isProxyNodeSearchMode.value
        ? `${t('searchProxyNode')} | Regex`
        : `${t('searchProxyGroup')} | Regex`
      const searchInput = (
        <div class={['relative w-32 flex-1', isLargeCtrlsBar.value && 'max-w-80']}>
          <button
            class="btn btn-circle btn-ghost btn-xs absolute top-1/2 left-1 z-20 h-6 min-h-6 w-6 -translate-y-1/2 p-0"
            title={
              isProxyNodeSearchMode.value ? t('proxySearchModeGlobal') : t('proxySearchModeGroup')
            }
            onClick={toggleProxySearchMode}
          >
            {isProxyNodeSearchMode.value ? (
              <GlobeAltIcon class="h-3.5 w-3.5" />
            ) : (
              <RectangleGroupIcon class="h-3.5 w-3.5" />
            )}
          </button>
          <TextInput
            inputId={searchId}
            v-model={proxiesFilter.value}
            placeholder={searchPlaceholder}
            clearable={true}
            class="w-full pl-7"
          />
        </div>
      )

      const pageSettings = (
        <PageSettings routeName={ROUTE_NAME.exits}>
          <div class="settings-grid">
            <label class="setting-item">
              <span class="setting-item-label">{t('sortBy')}</span>
              <select
                class="select min-h-11 w-full"
                v-model={proxySortType.value}
              >
                {Object.values(PROXY_SORT_TYPE).map((value) => (
                  <option
                    key={value}
                    value={value}
                  >
                    {t(value)}
                  </option>
                ))}
              </select>
            </label>
            {hasSmartGroup.value && (
              <label class="setting-item">
                <span class="setting-item-label">{t('useSmartGroupSort')}</span>
                <input
                  class="toggle"
                  type="checkbox"
                  v-model={useSmartGroupSort.value}
                />
              </label>
            )}
            <label class="setting-item">
              <span class="setting-item-label">{t('groupProxiesByProvider')}</span>
              <input
                type="checkbox"
                class="toggle"
                v-model={groupProxiesByProvider.value}
              />
            </label>
            <label class="setting-item">
              <span class="setting-item-label">{t('unavailableProxy')}</span>
              <input
                type="checkbox"
                class="toggle"
                v-model={hideUnavailableProxies.value}
              />
            </label>
            <label class="setting-item">
              <span class="setting-item-label">{t('manageHiddenGroup')}</span>
              <input
                class="toggle"
                type="checkbox"
                v-model={manageHiddenGroup.value}
              />
            </label>
            <label class="setting-item">
              <span class="setting-item-label">{t('automaticDisconnection')}</span>
              <input
                class="toggle"
                type="checkbox"
                v-model={automaticDisconnection.value}
              />
            </label>
            <label class="setting-item">
              <span class="setting-item-label">{t('displayFinalOutbound')}</span>
              <input
                class="toggle"
                type="checkbox"
                v-model={displayFinalOutbound.value}
              />
            </label>
            <label class="setting-item">
              <span class="setting-item-label">{t('disableProxiesPageTextSelect')}</span>
              <input
                class="toggle"
                type="checkbox"
                v-model={disableProxiesPageTextSelect.value}
              />
            </label>
            <div class="setting-item">
              <label
                for={cardWidthId}
                class="setting-item-label"
              >
                {t('minProxyCardWidth')}
              </label>
              <div class="join">
                <input
                  id={cardWidthId}
                  class="input join-item min-h-11 w-20"
                  type="number"
                  v-model={minProxyCardWidth.value}
                />
                <button
                  type="button"
                  class="btn join-item min-h-11"
                  onClick={handlerResetProxyCardWidth}
                >
                  {t('reset')}
                </button>
              </div>
            </div>
          </div>
        </PageSettings>
      )

      const content = !isLargeCtrlsBar.value ? (
        <div class="flex flex-col gap-2 p-2">
          {hasProviders.value && (
            <div class="flex gap-2">
              {tabs}
              {upgradeAllIcon}
            </div>
          )}
          <div class="flex w-full gap-2">
            {modeSelect}
            {searchInput}
            {manageEntriesIcon}
            {toggleCollapseAll}
            {latencyTestAll}
          </div>
        </div>
      ) : (
        <div class="flex gap-2 p-2">
          {hasProviders.value && tabs}
          {modeSelect}
          <div class="flex flex-1">{searchInput}</div>
          {upgradeAllIcon}
          {manageEntriesIcon}
          {toggleCollapseAll}
          {latencyTestAll}
        </div>
      )

      return (
        <CtrlsBar solid={foldersUiVisible.value}>
          {content}
          <div class="px-2 pb-2">
            <RouterLink
              class="btn btn-ghost btn-sm min-h-11"
              to={{ name: ROUTE_NAME.exitPreferences }}
            >
              {t('exitPreferences')}
            </RouterLink>
          </div>
          <FilterResultStatus
            active={Boolean(proxySearchKeyword.value)}
            inputId={searchId}
            matches={renderProxiesPageItems.value.length}
            total={proxySearchTotal.value}
            emptyMessage={t(
              proxiesTabShow.value === PROXY_TAB_TYPE.PROVIDER
                ? 'noMatchingProxyProviders'
                : 'noMatchingGroups',
            )}
            onClear={() => (proxiesFilter.value = '')}
          />
          {pageSettings}
        </CtrlsBar>
      )
    }
  },
})
