<script setup lang="ts">
import { withBase } from 'vitepress'
import { computed } from 'vue'

const props = defineProps<{
  title: string
  description: string
  href: string
  tag?: string
  icon?: string
}>()

const resolvedHref = computed(() => {
  if (props.href.startsWith('http://') || props.href.startsWith('https://')) {
    return props.href
  }
  return withBase(props.href)
})
</script>

<template>
  <a :href="resolvedHref" class="es-doc-card">
    <div class="es-doc-card-top">
      <span v-if="icon" class="es-doc-card-icon" aria-hidden="true">{{ icon }}</span>
      <span v-if="tag" class="es-doc-card-tag">{{ tag }}</span>
    </div>
    <div class="es-doc-card-title">
      <span>{{ title }}</span>
      <svg class="es-doc-card-arrow" width="14" height="14" viewBox="0 0 16 16" fill="none">
        <path
          d="M6 3.5L10.5 8L6 12.5"
          stroke="currentColor"
          stroke-width="1.5"
          stroke-linecap="round"
          stroke-linejoin="round"
        />
      </svg>
    </div>
    <p class="es-doc-card-desc">{{ description }}</p>
  </a>
</template>

<style scoped>
.es-doc-card {
  display: flex;
  flex-direction: column;
  padding: 16px 18px;
  border-radius: 10px;
  background-color: var(--medusa-bg-component);
  box-shadow: var(--medusa-elevation-card-rest);
  text-decoration: none !important;
  transition: box-shadow 0.16s ease, transform 0.16s ease, background-color 0.16s ease;
}

.es-doc-card:hover {
  box-shadow: var(--medusa-elevation-card-hover);
  transform: translateY(-1px);
}

.es-doc-card-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 10px;
}

.es-doc-card-top:empty {
  display: none;
}

.es-doc-card-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border-radius: 7px;
  font-family: var(--vp-font-family-mono);
  font-size: 13px;
  font-weight: 600;
  color: var(--medusa-fg-base);
  background: var(--medusa-bg-base);
  border: 1px solid var(--medusa-border-base);
}

.es-doc-card-tag {
  font-family: var(--vp-font-family-mono);
  font-size: 11px;
  font-weight: 500;
  padding: 2px 7px;
  border-radius: 5px;
  background: var(--medusa-tag-neutral-bg);
  border: 1px solid var(--medusa-tag-neutral-border);
  color: var(--medusa-tag-neutral-text);
}

.es-doc-card-title {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-size: 14.5px;
  font-weight: 600;
  line-height: 1.35;
  color: var(--medusa-fg-base);
  margin-bottom: 6px;
}

.es-doc-card-arrow {
  color: var(--medusa-fg-muted);
  flex-shrink: 0;
  transition: transform 0.15s ease, color 0.15s ease;
}

.es-doc-card:hover .es-doc-card-arrow {
  transform: translateX(2px);
  color: var(--es-brand);
}

.es-doc-card-desc {
  margin: 0 !important;
  font-size: 13px !important;
  line-height: 1.55 !important;
  color: var(--medusa-fg-subtle) !important;
}
</style>
