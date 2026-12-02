<template>
  <div class="flex min-h-11 items-baseline justify-between gap-3 px-(--app-panel-padding) py-2">
    <span class="max-w-1/2 wrap-anywhere text-(--app-text-muted)">{{ label }}</span>
    <span
      class="min-w-0 text-end wrap-anywhere"
      :class="mono && 'font-mono text-xs'"
      >{{ value }}</span
    >
  </div>
</template>

<script setup lang="ts">
defineProps<{
  label: string
  value: string
  mono?: boolean
}>()
</script>
