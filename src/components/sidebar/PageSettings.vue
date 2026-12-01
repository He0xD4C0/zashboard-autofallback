<template>
  <Teleport
    v-if="target && route.name === routeName"
    :to="target"
  >
    <div class="page-settings-content">
      <slot />
    </div>
  </Teleport>
</template>

<script lang="ts">
import type { InjectionKey, ShallowRef } from 'vue'

export const pageSettingsTarget: InjectionKey<Readonly<ShallowRef<HTMLElement | null>>> =
  Symbol('pageSettingsTarget')
</script>

<script setup lang="ts">
import { inject } from 'vue'
import { useRoute } from 'vue-router'

defineProps<{ routeName: string }>()

const route = useRoute()
const target = inject(pageSettingsTarget)
</script>

<style>
.page-settings-content > .settings-grid {
  min-inline-size: 0;
}

.page-settings-content .setting-item {
  flex-wrap: wrap;
  row-gap: 0.5rem;
}

.page-settings-content .setting-item-label {
  min-inline-size: min(100%, 6rem);
  overflow-wrap: anywhere;
}
</style>
