<template>
  <div class="libref-page">
    <PageHeader :title="messages.routes.graph" :description="messages.graph.description" />
    <div class="libref-card">
      <el-form @submit.prevent="load">
        <el-form-item :label="messages.common.mode">
          <LibrefSelect v-model="mode" class="libref-w-180">
            <el-option v-for="item in MODES" :key="item" :label="messages.graph.modes[item]" :value="item" />
          </LibrefSelect>
        </el-form-item>
        <el-form-item :label="messages.graph.entity">
          <el-input v-model="entity" clearable :placeholder="messages.graph.entityPlaceholder" class="libref-w-320" />
        </el-form-item>
        <el-form-item v-if="mode === 'path'" :label="messages.graph.target">
          <el-input v-model="target" clearable :placeholder="messages.graph.targetPlaceholder" class="libref-w-320" />
        </el-form-item>
        <el-form-item :label="messages.graph.direction">
          <LibrefSelect v-model="direction" :disabled="fixedDirection" class="libref-w-160">
            <el-option v-for="item in DIRECTIONS" :key="item" :label="messages.graph.directions[item]" :value="item" />
          </LibrefSelect>
        </el-form-item>
        <el-form-item :label="messages.graph.depth">
          <el-input-number v-model="depth" :min="1" :max="5" :disabled="mode === 'usage'" class="libref-w-120" />
        </el-form-item>
        <el-form-item :label="messages.graph.relationTypes">
          <TagInput v-model="relationTypes" :placeholder="messages.graph.relationPlaceholder" />
        </el-form-item>
        <el-form-item :label="messages.graph.filter">
          <el-checkbox v-model="includeAmbiguous">{{ messages.graph.includeAmbiguous }}</el-checkbox>
        </el-form-item>
        <ScopeFilter show-profile />
        <el-form-item>
          <el-button type="primary" :loading="loading" @click="load">{{ messages.common.query }}</el-button>
        </el-form-item>
      </el-form>
    </div>
    <LoadingPanel v-if="loading" />
    <ErrorState v-else-if="error" :message="error" :request-id="requestId" @retry="load" />
    <template v-else-if="graph">
      <div class="libref-card">
        <h4>{{ messages.graph.summary }}</h4>
        <KeyValue :entries="summaryEntries" />
        <p v-if="graph.truncated" class="libref-muted libref-mt-2">{{ messages.graph.truncated }}</p>
        <p v-if="!graph.found" class="libref-muted libref-mt-2">{{ messages.graph.notFound }}</p>
      </div>
      <div v-if="usageEntries.length > 0" class="libref-card">
        <h4>{{ messages.graph.usage }}</h4>
        <KeyValue :entries="usageEntries" />
      </div>
      <div class="libref-card">
        <h4>{{ messages.graph.nodes }}</h4>
        <EmptyState v-if="nodeRows.length === 0" :description="messages.graph.emptyNodes" />
        <RowTable v-else :rows="nodeRows" :columns="NODE_COLUMNS" :inspect-label="messages.graph.inspectNode" @inspect="openNode" />
      </div>
      <div class="libref-card">
        <h4>{{ messages.graph.edges }}</h4>
        <EmptyState v-if="edgeRows.length === 0" :description="messages.graph.emptyEdges" />
        <RowTable v-else :rows="edgeRows" :columns="EDGE_COLUMNS" />
      </div>
    </template>
    <EmptyState v-else :description="messages.graph.empty" />
  </div>
</template>

<script setup lang="ts">
import {
  ElButton, ElCheckbox, ElForm, ElFormItem, ElInput, ElInputNumber, ElOption,
} from 'element-plus';
import LibrefSelect from '../components/common/LibrefSelect.vue';
import { computed, ref } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { api, ApiError } from '../api/client';
import { type ColumnKey, type GraphEdge, type GraphNode, type GraphResponse } from '../api/types';
import ScopeFilter from '../components/business/ScopeFilter.vue';
import EmptyState from '../components/common/EmptyState.vue';
import ErrorState from '../components/common/ErrorState.vue';
import KeyValue, { type KeyValueEntry } from '../components/common/KeyValue.vue';
import LoadingPanel from '../components/common/LoadingPanel.vue';
import PageHeader from '../components/common/PageHeader.vue';
import RowTable from '../components/common/RowTable.vue';
import TagInput from '../components/common/TagInput.vue';
import { messages } from '../i18n';
import { notifyError } from '../stores/notify';
import { profileParams, scopeParams } from '../stores/scope';
import {
  applyScopeFromQuery,
  readList,
  readNumber,
  readOptionalBool,
  readString,
  scopeSnapshot,
  useQuerySync,
} from '../utils/query';

const MODES = ['neighbors', 'path', 'usage', 'community', 'impact'] as const;
type Mode = (typeof MODES)[number];
const DIRECTIONS = ['forward', 'backward', 'both'] as const;
type Direction = (typeof DIRECTIONS)[number];

const NODE_COLUMNS: readonly ColumnKey<GraphNode>[] = [
  'label', 'kind', 'confidence', 'source_table', 'evidence_ref', 'file', 'line_start',
];
const EDGE_COLUMNS: readonly ColumnKey<GraphEdge>[] = [
  'source', 'target', 'relation', 'confidence', 'weight', 'evidence_ref',
];

const route = useRoute();
const router = useRouter();
const { sync } = useQuerySync();
applyScopeFromQuery(route.query);

const requestedMode = readString(route.query.mode) as Mode;
const mode = ref<Mode>(MODES.includes(requestedMode) ? requestedMode : 'neighbors');
const entity = ref(readString(route.query.entity));
const target = ref(readString(route.query.target));
const requestedDirection = readString(route.query.direction) as Direction;
const direction = ref<Direction>(
  DIRECTIONS.includes(requestedDirection) ? requestedDirection : 'both',
);
const depth = ref<number | undefined>(
  route.query.depth ? readNumber(route.query.depth, 1) : undefined,
);
const relationTypes = ref<string[]>(readList(route.query.relation_types));
const includeAmbiguous = ref(readOptionalBool(route.query.include_ambiguous) ?? false);
const loading = ref(false);
const error = ref('');
const requestId = ref('');
const graph = ref<GraphResponse | null>(null);

const fixedDirection = computed(
  () => mode.value === 'usage' || mode.value === 'community' || mode.value === 'impact',
);

const nodeRows = computed<GraphNode[]>(() => graph.value?.nodes || []);
const edgeRows = computed<GraphEdge[]>(() => graph.value?.edges || []);

const summaryEntries = computed<KeyValueEntry[]>(() => {
  const value = graph.value;
  if (!value) return [];
  return [
    { label: messages.value.graph.modeLabel, value: value.mode },
    { label: messages.value.graph.seed, value: value.seed.label },
    { label: messages.value.graph.target, value: value.target?.label || messages.value.common.none },
    { label: messages.value.graph.found, value: value.found ? messages.value.common.yes : messages.value.common.no },
    { label: messages.value.graph.profile, value: value.profile || messages.value.common.none },
    { label: messages.value.graph.documentCount, value: String((value.documents || []).length) },
  ];
});

const usageEntries = computed<KeyValueEntry[]>(() => {
  const usage = graph.value?.usage;
  if (!usage) return [];
  return Object.entries(usage).map(([label, value]) => ({
    label,
    value: typeof value === 'object' ? JSON.stringify(value) : String(value ?? ''),
  }));
});

function effectiveDirection(): Direction {
  if (mode.value === 'impact') return 'backward';
  if (mode.value === 'usage' || mode.value === 'community') return 'both';
  return direction.value;
}

async function load(): Promise<void> {
  if (!entity.value.trim()) {
    notifyError(new Error(messages.value.graph.entityRequired), messages.value.common.missingParam);
    return;
  }
  if (mode.value === 'path' && !target.value.trim()) {
    notifyError(new Error(messages.value.graph.targetRequired), messages.value.common.missingParam);
    return;
  }
  const chosenDirection = effectiveDirection();
  sync({
    mode: mode.value,
    entity: entity.value.trim(),
    target: mode.value === 'path' ? target.value.trim() : undefined,
    direction: chosenDirection,
    depth: mode.value === 'usage' ? undefined : depth.value,
    relation_types: relationTypes.value,
    include_ambiguous: includeAmbiguous.value,
    ...scopeSnapshot(),
  });
  loading.value = true;
  error.value = '';
  try {
    const { data } = await api('/graph', {
      params: {
        mode: mode.value,
        entity: entity.value.trim(),
        target: mode.value === 'path' ? target.value.trim() : undefined,
        direction: chosenDirection,
        depth: mode.value === 'usage' ? undefined : depth.value,
        relation_types: relationTypes.value,
        include_ambiguous: includeAmbiguous.value,
        ...scopeParams(),
        ...profileParams(),
      },
    });
    graph.value = data;
  } catch (err) {
    error.value = err instanceof ApiError ? err.message : messages.value.graph.failed;
    requestId.value = err instanceof ApiError ? err.requestId : '';
  } finally {
    loading.value = false;
  }
}

function openNode(row: GraphNode): void {
  const scope = scopeParams();
  if (row.url) {
    void router.push({
      path: '/reader',
      query: {
        url: row.url,
        library: scope.library,
        version: scope.version,
        ecosystem: scope.ecosystem,
      },
    });
    return;
  }
  if (row.label) {
    void router.push({
      path: '/insights/symbols',
      query: {
        view: 'detail',
        api: row.label,
        library: scope.library,
        version: scope.version,
        ecosystem: scope.ecosystem,
        profile: scopeStoreProfile(),
      },
    });
  }
}

function scopeStoreProfile(): string | undefined {
  return profileParams().profile;
}

if (entity.value) void load();
</script>
