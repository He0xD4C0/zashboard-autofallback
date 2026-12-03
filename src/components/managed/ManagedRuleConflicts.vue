<template>
  <p
    v-if="conflicts.length === 1"
    class="text-sm"
  >
    {{ $t('managedRuleOverlap_' + conflicts[0]!.relation, conflicts[0]) }}
  </p>
  <details
    v-else-if="conflicts.length"
    class="text-sm"
  >
    <summary>{{ $t('managedRuleOverlapCount', { count: conflicts.length }) }}</summary>
    <ul class="list-disc space-y-1 ps-5">
      <li
        v-for="pair in conflicts"
        :key="pair.first + '-' + pair.second"
      >
        {{ $t('managedRuleOverlap_' + pair.relation, pair) }}
      </li>
    </ul>
  </details>
</template>

<script setup lang="ts">
import type { LocalRuleConflict } from '@/types/managed-panel'

defineProps<{ conflicts: LocalRuleConflict[] }>()
</script>
