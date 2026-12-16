<template>
  <div class="libref-page">
    <PageHeader :title="messages.routes.patterns" :description="messages.patternInsight.description" />
    <div class="libref-card">
      <h4>{{ messages.patternInsight.miningHealth }}</h4>
      <LoadingPanel v-if="healthLoading" :rows="2" />
      <div v-else-if="health" class="libref-health-grid">
        <KeyValue :entries="healthEntries" />
      </div>
      <p v-else class="libref-muted">{{ messages.patternInsight.healthUnavailable }}</p>
      <el-button size="small" class="libref-mt-2" @click="toggleDiagnostics">
        {{ diagnosticsOpen ? messages.patternInsight.hideDiagnostics : messages.patternInsight.showDiagnostics }}
      </el-button>
      <LoadingPanel v-if="diagnosticsLoading" :rows="2" />
      <KeyValue v-else-if="diagnosticsOpen && diagnosticsEntry" :entries="[diagnosticsEntry]" />
    </div>
    <div class="libref-card">
      <el-form label-position="top" class="libref-filter-form" @submit.prevent="load">
        <el-form-item :label="messages.common.view">
          <LibrefSelect v-model="view">
            <el-option v-for="item in VIEWS" :key="item" :label="messages.patternInsight.views[item]" :value="item" />
          </LibrefSelect>
        </el-form-item>
        <el-form-item :label="messages.patternInsight.pattern">
          <TagInput v-model="pattern" :placeholder="messages.patternInsight.patternPlaceholder" />
        </el-form-item>
        <el-form-item :label="messages.common.containing">
          <TagInput v-model="containing" :placeholder="messages.patternInsight.containingPlaceholder" />
        </el-form-item>
        <el-form-item :label="messages.patternInsight.prefix">
          <el-input v-model="prefix" clearable />
        </el-form-item>
        <ScopeFilter show-limit show-profile />
        <el-form-item class="libref-span-all">
          <el-checkbox v-model="advanced">{{ messages.common.advancedFilters }}</el-checkbox>
        </el-form-item>
        <template v-if="advanced">
          <el-form-item :label="messages.patternInsight.ordered">
            <LibrefSelect v-model="ordered">
              <el-option :label="messages.patternInsight.followConfig" value="default" />
              <el-option :label="messages.common.yes" value="true" />
              <el-option :label="messages.common.no" value="false" />
            </LibrefSelect>
          </el-form-item>
          <el-form-item :label="messages.common.dedup">
            <LibrefSelect v-model="dedup">
              <el-option :label="messages.patternInsight.followConfig" value="default" />
              <el-option :label="messages.common.yes" value="true" />
              <el-option :label="messages.common.no" value="false" />
            </LibrefSelect>
          </el-form-item>
          <el-form-item :label="messages.patternInsight.perFileLimit">
            <el-input-number v-model="perFileLimit" :min="1" :max="20" class="libref-w-full" />
          </el-form-item>
          <el-form-item :label="messages.patternInsight.api">
            <el-input v-model="apiName" clearable />
          </el-form-item>
          <el-form-item :label="messages.patternInsight.facet">
            <el-input v-model="facet" clearable />
          </el-form-item>
          <el-form-item :label="messages.patternInsight.value">
            <el-input v-model="value" clearable />
          </el-form-item>
          <el-form-item :label="messages.patternInsight.compareProfile">
            <el-input v-model="compareProfile" clearable />
          </el-form-item>
          <el-form-item :label="messages.patternInsight.file">
            <el-input v-model="file" clearable />
          </el-form-item>
          <el-form-item :label="messages.patternInsight.confidence">
            <TagInput v-model="confidence" :placeholder="messages.common.tagPlaceholder" />
          </el-form-item>
          <el-form-item :label="messages.patternInsight.exclude">
            <TagInput v-model="exclude" :placeholder="messages.common.tagPlaceholder" />
          </el-form-item>
          <el-form-item :label="messages.patternInsight.category">
            <el-input v-model="category" clearable />
          </el-form-item>
          <el-form-item :label="messages.patternInsight.workflow">
            <el-input v-model="workflow" clearable />
          </el-form-item>
          <el-form-item :label="messages.patternInsight.orderBySupport">
            <LibrefSelect v-model="orderBySupport">
              <el-option :label="messages.patternInsight.followConfig" value="default" />
              <el-option :label="messages.common.yes" value="true" />
              <el-option :label="messages.common.no" value="false" />
            </LibrefSelect>
          </el-form-item>
          <el-form-item :label="messages.patternInsight.minSupport">
            <el-input-number v-model="minSupport" :min="0" class="libref-w-full" />
          </el-form-item>
          <el-form-item :label="messages.patternInsight.maxSupport">
            <el-input-number v-model="maxSupport" :min="0" class="libref-w-full" />
          </el-form-item>
          <el-form-item :label="messages.patternInsight.minLength">
            <el-input-number v-model="minLen" :min="0" class="libref-w-full" />
          </el-form-item>
          <el-form-item :label="messages.patternInsight.maxLength">
            <el-input-number v-model="maxLen" :min="0" class="libref-w-full" />
          </el-form-item>
          <el-form-item :label="messages.patternInsight.minHits">
            <el-input-number v-model="minHits" :min="0" class="libref-w-full" />
          </el-form-item>
          <el-form-item :label="messages.patternInsight.minCalls">
            <el-input-number v-model="minCalls" :min="0" class="libref-w-full" />
          </el-form-item>
          <el-form-item :label="messages.patternInsight.minScopes">
            <el-input-number v-model="minScopes" :min="0" class="libref-w-full" />
          </el-form-item>
        </template>
        <el-form-item class="libref-span-all">
          <el-button type="primary" :loading="loading" @click="load">{{ messages.common.query }}</el-button>
        </el-form-item>
      </el-form>
    </div>
    <LoadingPanel v-if="loading" />
    <ErrorState v-else-if="error" :message="error" :request-id="requestId" @retry="load" />
    <template v-else-if="loaded">
      <EmptyState v-if="rows.length === 0" :description="messages.patternInsight.empty" />
      <EvidenceList
        v-else-if="view === 'evidence'"
        :rows="rows"
        :inspect-label="messages.common.verifyCalls"
        @inspect="forwardCalls"
        @feedback="forwardFeedback"
      />
      <RowTable v-else :rows="rows" :columns="columns" />
    </template>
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
import {
  field,
  type ColumnKey,
  type JsonRow,
  type MiningDiagnosticsRow,
  type MiningHealthResponse,
  type PatternInsightRow,
  type Row,
} from '../api/types';
import ScopeFilter from '../components/business/ScopeFilter.vue';
import EvidenceList from '../components/business/EvidenceList.vue';
import EmptyState from '../components/common/EmptyState.vue';
import ErrorState from '../components/common/ErrorState.vue';
import KeyValue, { type KeyValueEntry } from '../components/common/KeyValue.vue';
import LoadingPanel from '../components/common/LoadingPanel.vue';
import PageHeader from '../components/common/PageHeader.vue';
import RowTable from '../components/common/RowTable.vue';
import TagInput from '../components/common/TagInput.vue';
import { messages } from '../i18n';
import { notifyError } from '../stores/notify';
import { profileParams, scopeParams, scopeStore } from '../stores/scope';
import {
  applyScopeFromQuery,
  readList,
  readNumber,
  readOptionalBool,
  readString,
  scopeSnapshot,
  useQuerySync,
} from '../utils/query';

type TriState = 'default' | 'true' | 'false';
type View =
  | 'patterns' | 'evidence' | 'tree' | 'clusters' | 'health' | 'diagnostics'
  | 'labels' | 'snippets' | 'facets' | 'facet_metrics' | 'feature_summary'
  | 'cluster_labels' | 'drift';
const VIEWS: View[] = [
  'patterns', 'evidence', 'tree', 'clusters', 'health', 'diagnostics',
  'labels', 'snippets', 'facets', 'facet_metrics', 'feature_summary',
  'cluster_labels', 'drift',
];

const COLUMNS: Record<View, readonly ColumnKey<PatternInsightRow>[]> = {
  patterns: ['pattern', 'support', 'weighted_support'],
  evidence: [],
  tree: ['path', 'kind', 'calls', 'scopes'],
  clusters: ['representative', 'size', 'members'],
  health: ['patterns', 'total_support', 'reusability', 'diversity', 'clusters', 'unresolved_rate'],
  diagnostics: ['resolve_kinds', 'confidence', 'target_status', 'prefix_candidate_rate', 'relations', 'macro_coverage', 'parse_rates', 'facet_counts', 'mining_input'],
  labels: ['pattern', 'name', 'summary', 'category_path', 'workflow', 'model'],
  snippets: ['caller_file', 'caller', 'rendered'],
  facets: ['facet', 'value', 'calls', 'scopes'],
  facet_metrics: ['facet', 'value', 'calls', 'scopes', 'coverage', 'concentration', 'lift'],
  feature_summary: ['facets', 'patterns', 'total_support', 'reusability', 'diversity'],
  cluster_labels: ['cluster_key', 'members', 'name', 'summary', 'category_path', 'workflow', 'model'],
  drift: ['kind', 'pattern', 'facet', 'value', 'support_before', 'support_after', 'calls_before', 'calls_after', 'delta'],
};

const route = useRoute();
const router = useRouter();
const { sync } = useQuerySync();
applyScopeFromQuery(route.query);

const requested = readString(route.query.view) as View;
const view = ref<View>(VIEWS.includes(requested) ? requested : 'patterns');
const columns = computed(() => COLUMNS[view.value]);
const pattern = ref<string[]>(readList(route.query.pattern));
const containing = ref<string[]>(readList(route.query.containing));
const prefix = ref(readString(route.query.prefix));
const advanced = ref(
  Boolean(
    route.query.ordered || route.query.dedup || route.query.profile || route.query.facet ||
    route.query.confidence || route.query.min_support || route.query.compare_profile,
  ),
);
const ordered = ref<TriState>(readTri(route.query.ordered));
const dedup = ref<TriState>(readTri(route.query.dedup));
const orderBySupport = ref<TriState>(readTri(route.query.order_by_support));
const perFileLimit = ref<number | undefined>(
  route.query.per_file_limit ? readNumber(route.query.per_file_limit, 1) : undefined,
);
const apiName = ref(readString(route.query.api));
const facet = ref(readString(route.query.facet));
const value = ref(readString(route.query.value));
const compareProfile = ref(readString(route.query.compare_profile));
const file = ref(readString(route.query.file));
const confidence = ref<string[]>(readList(route.query.confidence));
const exclude = ref<string[]>(readList(route.query.exclude));
const category = ref(readString(route.query.category));
const workflow = ref(readString(route.query.workflow));
const minSupport = ref<number | undefined>(readOptionalNumber(route.query.min_support));
const maxSupport = ref<number | undefined>(readOptionalNumber(route.query.max_support));
const minLen = ref<number | undefined>(readOptionalNumber(route.query.min_len));
const maxLen = ref<number | undefined>(readOptionalNumber(route.query.max_len));
const minHits = ref<number | undefined>(readOptionalNumber(route.query.min_hits));
const minCalls = ref<number | undefined>(readOptionalNumber(route.query.min_calls));
const minScopes = ref<number | undefined>(readOptionalNumber(route.query.min_scopes));
const loading = ref(false);
const loaded = ref(false);
const error = ref('');
const requestId = ref('');
const rows = ref<PatternInsightRow[]>([]);
const health = ref<MiningHealthResponse | null>(null);
const healthLoading = ref(false);
const diagnostics = ref<MiningDiagnosticsRow | null>(null);
const diagnosticsOpen = ref(false);
const diagnosticsLoading = ref(false);
const diagnosticsEntry = computed<KeyValueEntry | null>(() => {
  if (!diagnostics.value) return null;
  return {
    label: messages.value.patternInsight.diagnosticsTitle,
    value: JSON.stringify(diagnostics.value, null, 2),
  };
});

const healthEntries = computed<KeyValueEntry[]>(() => {
  if (!health.value) return [];
  return Object.entries(health.value).map(([label, value]) => ({
    label,
    value: typeof value === 'object' ? JSON.stringify(value) : String(value ?? ''),
  }));
});

function readTri(value: unknown): TriState {
  const parsed = readOptionalBool(value as string | string[] | null | undefined);
  return parsed === null ? 'default' : parsed ? 'true' : 'false';
}

function readOptionalNumber(value: unknown): number | undefined {
  const raw = readString(value as string | string[] | null | undefined);
  return raw ? readNumber(raw, 0) : undefined;
}

function triParam(value: TriState): boolean | undefined {
  if (value === 'default') return undefined;
  return value === 'true';
}

async function toggleDiagnostics(): Promise<void> {
  diagnosticsOpen.value = !diagnosticsOpen.value;
  if (!diagnosticsOpen.value || diagnostics.value) return;
  diagnosticsLoading.value = true;
  try {
    const { data } = await api('/mining-diagnostics', {
      params: { ...scopeParams(), ...profileParams() },
    });
    diagnostics.value = data;
  } catch {
    diagnostics.value = null;
  } finally {
    diagnosticsLoading.value = false;
  }
}

async function loadHealth(): Promise<void> {
  healthLoading.value = true;
  try {
    const { data } = await api('/mining-health', {
      params: { ...scopeParams(), ...profileParams() },
    });
    health.value = data;
  } catch {
    health.value = null;
  } finally {
    healthLoading.value = false;
  }
}

function validate(): boolean {
  if ((view.value === 'evidence' || view.value === 'snippets') && pattern.value.length === 0) {
    notifyError(new Error(messages.value.patternInsight.patternRequired), messages.value.common.missingParam);
    return false;
  }
  if (view.value === 'facet_metrics' && (!facet.value.trim() || !value.value.trim())) {
    notifyError(new Error(messages.value.patternInsight.facetValueRequired), messages.value.common.missingParam);
    return false;
  }
  if (view.value === 'drift' && !compareProfile.value.trim()) {
    notifyError(new Error(messages.value.patternInsight.compareProfileRequired), messages.value.common.missingParam);
    return false;
  }
  return true;
}

async function load(): Promise<void> {
  if (!validate()) return;
  sync({
    view: view.value,
    pattern: pattern.value,
    containing: containing.value,
    prefix: prefix.value,
    ordered: triParam(ordered.value),
    dedup: triParam(dedup.value),
    order_by_support: triParam(orderBySupport.value),
    per_file_limit: perFileLimit.value,
    api: apiName.value,
    facet: facet.value,
    value: value.value,
    compare_profile: compareProfile.value,
    file: file.value,
    confidence: confidence.value,
    exclude: exclude.value,
    category: category.value,
    workflow: workflow.value,
    min_support: minSupport.value,
    max_support: maxSupport.value,
    min_len: minLen.value,
    max_len: maxLen.value,
    min_hits: minHits.value,
    min_calls: minCalls.value,
    min_scopes: minScopes.value,
    limit: scopeStore.resultLimit,
    ...scopeSnapshot(),
  });
  loading.value = true;
  error.value = '';
  try {
    const { data } = await api('/pattern-insight', {
      params: {
        view: view.value,
        pattern: pattern.value,
        containing: containing.value,
        prefix: prefix.value || undefined,
        ordered: triParam(ordered.value),
        dedup: triParam(dedup.value),
        order_by_support: triParam(orderBySupport.value),
        per_file_limit: perFileLimit.value,
        api: apiName.value || undefined,
        facet: facet.value || undefined,
        value: value.value || undefined,
        compare_profile: compareProfile.value || undefined,
        file: file.value || undefined,
        confidence: confidence.value,
        exclude: exclude.value,
        category: category.value || undefined,
        workflow: workflow.value || undefined,
        min_support: minSupport.value,
        max_support: maxSupport.value,
        min_len: minLen.value,
        max_len: maxLen.value,
        min_hits: minHits.value,
        min_calls: minCalls.value,
        min_scopes: minScopes.value,
        limit: scopeStore.resultLimit,
        ...scopeParams(),
        ...profileParams(),
      },
    });
    rows.value = data.items as PatternInsightRow[];
    loaded.value = true;
  } catch (err) {
    error.value = err instanceof ApiError ? err.message : messages.value.common.queryFailed;
    requestId.value = err instanceof ApiError ? err.requestId : '';
  } finally {
    loading.value = false;
  }
}

function forwardCalls(row: Row): void {
  const calls = field(row, 'calls');
  const first = Array.isArray(calls) && calls.length > 0 && calls[0] ? calls[0] : null;
  const callee = first && typeof first === 'object' ? (first as JsonRow).callee : field(row, 'callee');
  void router.push({
    path: '/insights/calls',
    query: { view: 'callee', api: typeof callee === 'string' ? callee : undefined },
  });
}

function forwardFeedback(row: Row): void {
  // Evidence rows carry no entity id; target the pattern context instead of
  // inventing a call-instance identifier the contract does not provide.
  const entityId = Number(field(row, 'entity_id'));
  const pattern = String(field(row, 'pattern') || '');
  void router.push({
    path: '/feedback',
    query: {
      entity_type: Number.isFinite(entityId) && entityId > 0 ? 'call_instance' : 'api_entity',
      entity_id: Number.isFinite(entityId) && entityId > 0 ? String(entityId) : undefined,
      body: pattern,
    },
  });
}

void loadHealth();
if (route.query.view || route.query.pattern || route.query.facet) void load();
</script>

<style scoped>
.libref-health-grid {
  max-width: var(--content-narrow);
}
</style>
