<script setup lang="ts">
defineProps<{
  cols?: 2 | 3
}>()
</script>

<template>
  <div class="es-card-grid" :class="[`cols-${cols ?? 2}`]">
    <slot />
  </div>
</template>

<style scoped>
.es-card-grid {
  display: grid;
  gap: 14px;
  margin: 20px 0 28px;
}

.es-card-grid.cols-2 {
  grid-template-columns: repeat(2, minmax(0, 1fr));
}

.es-card-grid.cols-3 {
  grid-template-columns: repeat(3, minmax(0, 1fr));
}

@media (max-width: 900px) {
  .es-card-grid.cols-3 {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 640px) {
  .es-card-grid.cols-2,
  .es-card-grid.cols-3 {
    grid-template-columns: 1fr;
  }
}
</style>
