<template>
  <div class="libref-results">
    <el-card
      v-for="item in items"
      :key="item.id"
      shadow="never"
      class="libref-result-card"
    >
      <div class="libref-result-title libref-meta-row libref-between">
        <span class="libref-ellipsis" :title="item.title || item.url">{{ item.title || item.url }}</span>
        <el-tag size="small" type="info">{{ scoreText(item.score) }}</el-tag>
      </div>
      <div class="libref-muted libref-mono libref-ellipsis" :title="item.url">{{ item.url }}</div>
      <p class="libref-result-snippet">{{ item.snippet }}</p>
      <div class="libref-result-meta libref-meta-row">
        <el-tag v-if="item.library" size="small">{{ item.library }}</el-tag>
        <el-tag v-if="item.version" size="small" type="info">{{ item.version }}</el-tag>
        <span class="libref-muted">{{ item.path }}</span>
        <span class="libref-result-actions libref-inline-actions">
          <el-button link type="primary" size="small" @click="emit('open-read', item)">
            {{ messages.common.read }}
          </el-button>
          <el-button link type="primary" size="small" @click="emit('open-answer', item)">
            {{ messages.common.answer }}
          </el-button>
        </span>
      </div>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { ElButton, ElCard, ElTag } from 'element-plus';
import type { SearchItem } from '../../api/types';
import { messages } from '../../i18n';

defineProps<{ items: SearchItem[] }>();
const emit = defineEmits<{
  'open-read': [item: SearchItem];
  'open-answer': [item: SearchItem];
}>();

function scoreText(score: number): string {
  return messages.value.common.score(score);
}
</script>

<style scoped>
.libref-result-card {
  margin-bottom: var(--sp-3);
}
.libref-result-title {
  font-weight: var(--fw-semibold);
  margin-bottom: var(--sp-1);
}
.libref-result-snippet {
  margin: var(--sp-2) 0;
  font-size: var(--fs-base);
  line-height: var(--lh-body);
}
.libref-result-actions {
  margin-left: auto;
}
</style>
