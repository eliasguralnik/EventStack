<script setup lang="ts">
import { ref } from 'vue'

const copied = ref(false)
const cmd = 'pip install "eventstack[http]"'

async function copyCmd() {
  try {
    await navigator.clipboard.writeText(cmd)
    copied.value = true
    setTimeout(() => {
      copied.value = false
    }, 1600)
  } catch {
    // ignore clipboard errors
  }
}
</script>

<template>
  <div class="es-install-bar">
    <span class="es-install-prompt">$</span>
    <code class="es-install-code">{{ cmd }}</code>
    <button type="button" class="es-install-copy" @click="copyCmd">
      {{ copied ? 'Copied' : 'Copy' }}
    </button>
  </div>
</template>

<style scoped>
.es-install-bar {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  padding: 6px 8px 6px 14px;
  border-radius: 8px;
  background: var(--medusa-bg-subtle);
  box-shadow: var(--medusa-elevation-card-rest);
  font-family: var(--vp-font-family-mono);
  font-size: 13px;
}

.es-install-prompt {
  color: var(--es-brand);
  user-select: none;
  font-weight: 600;
}

.es-install-code {
  background: transparent !important;
  border: none !important;
  padding: 0 !important;
  color: var(--medusa-fg-base) !important;
  font-size: 13px !important;
}

.es-install-copy {
  font-family: var(--vp-font-family-base);
  font-size: 12px;
  font-weight: 500;
  padding: 4px 10px;
  border-radius: 6px;
  color: var(--medusa-fg-base);
  background: var(--medusa-bg-base);
  box-shadow: var(--medusa-button-neutral);
  cursor: pointer;
  transition: background 0.15s ease;
}

.es-install-copy:hover {
  background: var(--medusa-bg-hover);
}
</style>
