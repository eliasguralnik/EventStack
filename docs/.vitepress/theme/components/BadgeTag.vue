<script setup lang="ts">
defineProps<{
  tone?: 'neutral' | 'orange' | 'blue' | 'green' | 'purple'
}>()
</script>

<template>
  <span class="es-badge-tag" :class="[`tone-${tone ?? 'neutral'}`]">
    <slot />
  </span>
</template>

<style scoped>
.es-badge-tag {
  display: inline-flex;
  align-items: center;
  font-family: var(--vp-font-family-mono);
  font-size: 11.5px;
  font-weight: 500;
  line-height: 1.4;
  padding: 1px 7px;
  border-radius: 5px;
  vertical-align: middle;
}

.tone-neutral {
  background: var(--medusa-tag-neutral-bg);
  border: 1px solid var(--medusa-tag-neutral-border);
  color: var(--medusa-tag-neutral-text);
}

.tone-orange {
  background: var(--medusa-tag-orange-bg);
  border: 1px solid var(--medusa-tag-orange-border);
  color: var(--medusa-tag-orange-text);
}

.tone-blue {
  background: var(--medusa-tag-blue-bg);
  border: 1px solid var(--medusa-tag-blue-border);
  color: var(--medusa-tag-blue-text);
}

.tone-green {
  background: var(--medusa-tag-green-bg);
  border: 1px solid var(--medusa-tag-green-border);
  color: var(--medusa-tag-green-text);
}

.tone-purple {
  background: var(--medusa-tag-purple-bg);
  border: 1px solid var(--medusa-tag-purple-border);
  color: var(--medusa-tag-purple-text);
}
</style>
