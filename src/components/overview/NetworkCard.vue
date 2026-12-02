<template>
  <div class="network-card base-container w-full p-(--app-panel-padding)">
    <div class="network-card-grid grid grid-cols-1 gap-(--app-page-gap)">
      <ConnectionStatus />
      <IPCheck />
    </div>
  </div>
</template>

<script setup lang="ts">
import ConnectionStatus from '@/components/overview/ConnectionStatus.vue'
import IPCheck from '@/components/overview/IPCheck.vue'
</script>

<style scoped>
.network-card {
  container: network / inline-size;
}

@container network (inline-size >= 44rem) {
  .network-card-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
