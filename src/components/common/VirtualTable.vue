<template>
  <div
    ref="parentRef"
    class="base-container dashboard-table-frame"
    tabindex="0"
    role="region"
    :aria-label="label"
  >
    <div class="table-glass min-w-min">
      <table :class="['table', sizeOfTable, tableClass]">
        <caption class="sr-only">{{ label }}</caption>
        <thead class="dashboard-table-head z-10">
          <tr
            v-for="headerGroup in tanstackTable.getHeaderGroups()"
            :key="headerGroup.id"
          >
            <th
              v-for="header in headerGroup.headers"
              :key="header.id"
              :colSpan="header.colSpan"
              scope="col"
              class="relative"
              :aria-sort="
                sorting[0]?.id === header.column.id
                  ? (sorting[0].desc ? 'descending' : 'ascending')
                  : undefined
              "
              :class="[
                inheritedStyle,
                header.column.columnDef.meta?.headerClass,
                header.column.getCanSort() && 'cursor-pointer select-none',
              ]"
            >
              <component
                :is="header.column.getCanSort() ? 'button' : 'span'"
                :type="header.column.getCanSort() ? 'button' : undefined"
                class="inline-flex w-full items-center gap-1 rounded-sm text-start whitespace-nowrap"
                :class="header.column.getCanSort() && 'after:absolute after:inset-0'"
                :onClick="header.column.getCanSort() ? header.column.getToggleSortingHandler() : undefined"
              >
                <FlexRender
                  v-if="!header.isPlaceholder"
                  :render="header.column.columnDef.header"
                  :props="header.getContext()"
                />
                <ArrowUpCircleIcon
                  v-if="header.column.getIsSorted() === 'asc'"
                  class="size-4"
                  aria-hidden="true"
                />
                <ArrowDownCircleIcon
                  v-if="header.column.getIsSorted() === 'desc'"
                  class="size-4"
                  aria-hidden="true"
                />
              </component>
            </th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="rows.length === 0">
            <td
              :colspan="tanstackTable.getVisibleLeafColumns().length"
              class="h-[clamp(8rem,40dvh,18rem)] text-(--app-text-muted)"
            >
              <div class="flex h-full flex-col items-center justify-center gap-3 px-6 text-center">
                <CircleStackIcon class="h-10 w-10 opacity-60" />
                <div class="text-base">{{ t('noData') }}</div>
              </div>
            </td>
          </tr>
          <template v-else>
            <tr
              v-if="paddingTop > 0"
              aria-hidden="true"
              :style="{ height: `${paddingTop}px` }"
            ></tr>
            <tr
              v-for="virtualRow in virtualRows"
              :key="virtualRow.key.toString()"
              :style="{ height: `${estimateSize}px` }"
              class="hover:bg-(--table-hover)!"
              :class="[
                virtualRow.index % 2 === 0 && 'table-row-stripe',
                rowClass?.(rows[virtualRow.index].original),
              ]"
              @click="emits('rowClick', rows[virtualRow.index].original)"
            >
              <td
                v-for="cell in rows[virtualRow.index].getVisibleCells()"
                :key="cell.id"
                class="max-w-xl truncate text-sm whitespace-nowrap"
                :class="cell.column.columnDef.meta?.cellClass"
                :title="cellTitle(cell)"
                @contextmenu="handleCellRightClick($event, cell)"
              >
                <FlexRender
                  v-if="!cell.getIsPlaceholder()"
                  :render="cell.column.columnDef.cell"
                  :props="cell.getContext()"
                />
              </td>
            </tr>
            <tr
              v-if="paddingBottom > 0"
              aria-hidden="true"
              :style="{ height: `${paddingBottom}px` }"
            ></tr>
          </template>
        </tbody>
      </table>
    </div>
  </div>
</template>

<script setup lang="ts" generic="T">
import { TABLE_SIZE } from '@/constant'
import { backgroundImage } from '@/helper/indexeddb'
import { showNotification } from '@/helper/notification'
import { useStorage } from '@/composables/use-storage'
import { tableSize } from '@/store/settings'
import { ArrowDownCircleIcon, ArrowUpCircleIcon, CircleStackIcon } from '@heroicons/vue/24/outline'
import {
  FlexRender,
  getCoreRowModel,
  getSortedRowModel,
  isFunction,
  useVueTable,
  type Cell,
  type ColumnDef,
  type SortingState,
  type VisibilityState,
} from '@tanstack/vue-table'
import { useVirtualizer } from '@tanstack/vue-virtual'
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'

const props = withDefaults(
  defineProps<{
    label: string
    data: T[]
    columns: ColumnDef<T>[]
    sortingKey: string
    initialSorting?: SortingState
    estimateSize?: number
    overscan?: number
    columnVisibility?: VisibilityState
    rowClass?: (row: T) => string | undefined
    tableClass?: string
  }>(),
  {
    estimateSize: 36,
    overscan: 24,
  },
)

const emits = defineEmits<{
  (e: 'rowClick', row: T): void
}>()

const { t } = useI18n()

const sorting = useStorage<SortingState>(props.sortingKey, () => props.initialSorting ?? [])

const tanstackTable = useVueTable({
  get data() {
    return props.data
  },
  get columns() {
    return props.columns
  },
  state: {
    get sorting() {
      return sorting.value
    },
    get columnVisibility() {
      return props.columnVisibility ?? {}
    },
  },
  onSortingChange: (updater) => {
    sorting.value = isFunction(updater) ? updater(sorting.value) : updater
  },
  getSortedRowModel: getSortedRowModel(),
  getCoreRowModel: getCoreRowModel(),
})

const rows = computed(() => tanstackTable.getRowModel().rows)

const parentRef = ref<HTMLElement | null>(null)
const rowVirtualizerOptions = computed(() => {
  return {
    count: rows.value.length,
    getScrollElement: () => parentRef.value,
    estimateSize: () => props.estimateSize,
    overscan: props.overscan,
  }
})

const rowVirtualizer = useVirtualizer(rowVirtualizerOptions)
const virtualRows = computed(() => rowVirtualizer.value.getVirtualItems())
const paddingTop = computed(() => virtualRows.value[0]?.start ?? 0)
const paddingBottom = computed(() => {
  const last = virtualRows.value[virtualRows.value.length - 1]

  if (!last) {
    return 0
  }

  return rowVirtualizer.value.getTotalSize() - last.end
})

const classMap = {
  [TABLE_SIZE.SMALL]: 'table-xs',
  [TABLE_SIZE.LARGE]: 'table-sm',
}
const sizeOfTable = computed(() => classMap[tableSize.value])

const inheritedStyle = computed(() => {
  const baseStyle = 'bg-inherit'

  if (!backgroundImage.value) {
    return baseStyle
  }

  return `${baseStyle} backdrop-blur-sm`
})

const cellTitle = (cell: Cell<T, unknown>) => {
  if (cell.column.columnDef.meta?.noCellTitle) {
    return undefined
  }

  const value = cell.getValue()

  return typeof value === 'string' || typeof value === 'number' ? String(value) : undefined
}

const copyToClipboard = async (text: string) => {
  try {
    await navigator.clipboard.writeText(text)
    showNotification({
      content: 'copySuccess',
      type: 'alert-success',
      timeout: 2000,
    })
  } catch {
    const textArea = document.createElement('textarea')

    textArea.value = text
    document.body.appendChild(textArea)
    textArea.select()
    try {
      document.execCommand('copy')
      showNotification({
        content: 'copySuccess',
        type: 'alert-success',
        timeout: 2000,
      })
    } catch (error) {
      console.error('复制失败:', error)
    }
    document.body.removeChild(textArea)
  }
}

const handleCellRightClick = (event: MouseEvent, cell: Cell<T, unknown>) => {
  const cellValue = cellTitle(cell)

  if (cellValue && cellValue !== '-') {
    event.preventDefault()
    copyToClipboard(cellValue)
  }
}
</script>
