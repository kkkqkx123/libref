<template>
  <LibrefSelect
    v-model="model"
    filterable
    clearable
    :placeholder="placeholder"
    @change="emit('change', model)"
  >
    <el-option
      v-for="item in mergedOptions"
      :key="item"
      :label="item"
      :value="item"
    />
  </LibrefSelect>
</template>

<script setup lang="ts">
import { ElOption } from 'element-plus';
import LibrefSelect from './LibrefSelect.vue';
import { computed } from 'vue';

// Closed-set filter for the ecosystems already present in the data.
// Typing only narrows the option list (filterable); the value still comes
// from the list, never from free text. The current value joins the options
// when it is not among them (shared-link or persisted scope values), so an
// out-of-list filter stays visible and clearable instead of rendering blank.
const props = defineProps<{ options: string[]; placeholder?: string }>();
const emit = defineEmits<{ change: [value: string] }>();
const model = defineModel<string>({ default: '' });

const mergedOptions = computed(() => {
  const options = [...props.options];
  if (model.value && !options.includes(model.value)) options.unshift(model.value);
  return options;
});
</script>
