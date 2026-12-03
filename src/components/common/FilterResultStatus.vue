<template>
  <div :class="active && 'flex flex-wrap items-center gap-x-3 px-3 pb-2 text-sm'">
    <p
      role="status"
      aria-atomic="true"
    >
      <template v-if="active">
        <span v-if="matches === 0">{{ emptyMessage }} · </span>
        {{ $t('filterResultCount', { matches, total }) }}
      </template>
    </p>
    <button
      v-if="active && matches === 0"
      type="button"
      class="btn btn-sm min-h-11"
      @click="clearSearch"
    >
      {{ $t('clearSearch') }}
    </button>
  </div>
</template>

<script lang="ts" setup>
const props = defineProps<{
  active: boolean
  matches: number
  total: number
  emptyMessage: string
  inputId: string
}>()
const emit = defineEmits<{ clear: [] }>()
function clearSearch() {
  document.getElementById(props.inputId)?.focus()
  emit('clear')
}
</script>
