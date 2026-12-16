<template>
  <ElSelect
    v-bind="$attrs"
    v-model="model"
    placement="bottom"
    :fallback-placements="['bottom', 'top', 'right', 'left']"
    fit-input-width
  >
    <template v-for="(_, name) in $slots" #[name]="slotProps">
      <slot :name="name" v-bind="slotProps" />
    </template>
  </ElSelect>
</template>

<script setup lang="ts" generic="Model extends string | number | boolean | Array<string | number | boolean>">
import { ElSelect } from 'element-plus';

// Shared select chrome: the dropdown panel is centered under the input and
// sized to the input width, so panel edges, panel center, and the popper
// arrow coincide with the input instead of hanging off its leading edge
// whenever an option label is wider than the input. All other props,
// listeners, and slots fall through to the underlying Element Plus select.
defineOptions({ inheritAttrs: false });

const model = defineModel<Model>();
</script>
