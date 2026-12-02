<template>
  <nav
    ref="navigation"
    :aria-label="t('shellNavigation')"
  >
    <div
      v-for="group in groups"
      :key="group.label"
      class="workspace-navigation-group"
    >
      <h2
        :id="`${navigationId}-${group.label}`"
        class="text-base-content/70 px-2 pb-1 text-xs font-semibold"
        :class="{ 'sr-only': collapsed }"
      >
        {{ t(group.label) }}
      </h2>
      <ul
        :aria-labelledby="`${navigationId}-${group.label}`"
        class="grid gap-1"
      >
        <li
          v-for="name in group.routes"
          :key="name"
        >
          <RouterLink
            v-slot="{ href, navigate }"
            :to="{ name }"
            custom
          >
            <a
              :href="href"
              :aria-label="t(routeLabel(name))"
              :aria-current="
                route.name === name ? 'page' : primaryRoute === name ? 'location' : undefined
              "
              :title="collapsed ? t(routeLabel(name)) : undefined"
              class="nav-item min-h-11 gap-2.5 text-sm"
              :class="collapsed ? 'mx-auto w-11 justify-center' : 'w-full px-2'"
              @click="select($event, navigate)"
            >
              <component
                :is="ROUTE_ICON_MAP[name]"
                class="nav-item-icon size-5"
                aria-hidden="true"
              />
              <span
                v-if="!collapsed"
                class="min-w-0 leading-snug wrap-anywhere"
                >{{ t(routeLabel(name)) }}</span
              >
            </a>
          </RouterLink>
        </li>
      </ul>
    </div>
  </nav>
</template>

<script setup lang="ts">
import {
  routeLabel,
  workspaceNavigationGroups,
  workspacePrimaryRoute,
} from '@/config/workspace-navigation'
import { ROUTE_ICON_MAP, type ROUTE_NAME } from '@/constant'
import { renderRoutes } from '@/helper'
import { computed, useId, useTemplateRef, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { RouterLink, useRoute } from 'vue-router'

defineProps<{ collapsed?: boolean }>()
const emit = defineEmits<{ navigate: [] }>()
const { t } = useI18n()
const route = useRoute()
const navigationId = useId()
const navigation = useTemplateRef<HTMLElement>('navigation')

const primaryRoute = computed(() => workspacePrimaryRoute(route.name as ROUTE_NAME))
const groups = computed(() =>
  workspaceNavigationGroups
    .map((group) => ({
      ...group,
      routes: group.routes.filter((name) => renderRoutes.value.includes(name)),
    }))
    .filter((group) => group.routes.length),
)

watch(
  [primaryRoute, navigation],
  ([, nav]) => {
    if (!nav) return
    const active = nav.querySelector('[aria-current="page"], [aria-current="location"]')
    if (!active) return

    // Scrolling the link itself also moves the browser's starting point for Tab.
    const link = active.getBoundingClientRect()
    const bounds = nav.getBoundingClientRect()
    if (link.top < bounds.top) nav.scrollTop += link.top - bounds.top
    else if (link.bottom > bounds.bottom) nav.scrollTop += link.bottom - bounds.bottom
  },
  { flush: 'post' },
)

function select(event: MouseEvent, navigate: (event?: MouseEvent) => void) {
  void navigate(event)
  if (event.button === 0 && !event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey) {
    emit('navigate')
  }
}
</script>

<style scoped>
.workspace-navigation-group + .workspace-navigation-group {
  margin-block-start: 0.75rem;
  border-block-start: 1px solid var(--color-base-border);
  padding-block-start: 0.75rem;
}

.nav-item:is([aria-current='page'], [aria-current='location']) {
  background-color: color-mix(in srgb, var(--color-primary) 16%, transparent);
  font-weight: 650;
  box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--color-primary) 35%, transparent);
}

.nav-item:is([aria-current='page'], [aria-current='location'])::before {
  position: absolute;
  inset-inline-start: 0;
  inset-block: 0.625rem;
  inline-size: 0.1875rem;
  border-radius: 1rem;
  background-color: currentColor;
  content: '';
}

@media (forced-colors: active) {
  .nav-item:is([aria-current='page'], [aria-current='location']) {
    border: 1px solid Highlight;
  }
}
</style>
