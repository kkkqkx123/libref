<template>
  <span class="libref-health" :class="tone">
    <span class="libref-health-dot" />
    {{ label }}
  </span>
</template>

<script setup lang="ts">
import { computed } from 'vue';

const props = defineProps<{ state: 'ok' | 'degraded' | 'unknown'; label: string }>();

const tone = computed(() => `libref-health-${props.state}`);
</script>

<style scoped>
.libref-health {
  display: inline-flex;
  align-items: center;
  gap: var(--sp-1-5);
  font-size: var(--fs-sm);
  font-weight: var(--fw-medium);
}
.libref-health-dot {
  width: var(--size-dot);
  height: var(--size-dot);
  border-radius: var(--radius-circle);
  background: var(--text-placeholder);
}
.libref-health-ok .libref-health-dot {
  background: var(--semantic-success);
}
.libref-health-degraded .libref-health-dot {
  background: var(--semantic-warning);
}
</style>
