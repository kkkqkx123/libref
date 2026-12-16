<template>
  <div class="libref-page">
    <PageHeader :title="messages.routes.apiInsight" :description="messages.apiInsight.description" />
    <div class="libref-card">
      <el-form label-position="top" class="libref-filter-form" @submit.prevent="load">
        <el-form-item :label="messages.common.view" class="libref-span-all">
          <el-radio-group v-model="view">
            <el-radio-button value="usage">{{ messages.apiInsight.usage }}</el-radio-button>
            <el-radio-button value="related">{{ messages.apiInsight.related }}</el-radio-button>
            <el-radio-button value="args">{{ messages.apiInsight.args }}</el-radio-button>
            <el-radio-button value="common">{{ messages.apiInsight.common }}</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="API">
          <el-input v-model="apiName" clearable :placeholder="messages.apiInsight.apiPlaceholder" />
        </el-form-item>
        <el-form-item v-if="view === 'common'" :label="messages.apiInsight.multipleApis">
          <TagInput v-model="apis" :placeholder="messages.common.tagPlaceholder" />
        </el-form-item>
        <ScopeFilter show-limit show-profile />
        <el-form-item class="libref-span-all">
          <el-checkbox v-model="advanced">{{ messages.common.advancedFilters }}</el-checkbox>
        </el-form-item>
        <template v-if="advanced">
          <el-form-item :label="messages.callInsight.filter">
            <el-checkbox v-model="includeAmbiguous">{{ messages.apiInsight.includeAmbiguous }}</el-checkbox>
          </el-form-item>
          <el-form-item :label="messages.callInsight.resolveKinds">
            <TagInput v-model="resolveKinds" :placeholder="messages.callInsight.resolveKindsPlaceholder" />
          </el-form-item>
          <el-form-item :label="messages.callInsight.relationKinds">
            <TagInput v-model="relationKinds" :placeholder="messages.common.tagPlaceholder" />
          </el-form-item>
          <el-form-item :label="messages.callInsight.argCount">
            <div class="libref-range-row">
              <el-input-number v-model="minArgs" :min="0" :placeholder="messages.common.min" class="libref-w-full" />
              <span class="libref-muted">—</span>
              <el-input-number v-model="maxArgs" :min="0" :placeholder="messages.common.max" class="libref-w-full" />
            </div>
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
      <EmptyState v-if="rows.length === 0" :description="messages.common.noDataUnderCondition" />
      <EvidenceList v-else :rows="rows" @feedback="forwardFeedback" />
    </template>
  </div>
</template>

<script setup lang="ts">
import { ElButton, ElCheckbox, ElForm, ElFormItem, ElInput, ElInputNumber, ElRadioButton, ElRadioGroup } from 'element-plus';
import { computed, ref } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { api, ApiError } from '../api/client';
import { field, type ApiInsightRow, type Row } from '../api/types';
import ScopeFilter from '../components/business/ScopeFilter.vue';
import EvidenceList from '../components/business/EvidenceList.vue';
import EmptyState from '../components/common/EmptyState.vue';
import ErrorState from '../components/common/ErrorState.vue';
import LoadingPanel from '../components/common/LoadingPanel.vue';
import PageHeader from '../components/common/PageHeader.vue';
import TagInput from '../components/common/TagInput.vue';
import { messages } from '../i18n';
import { notifyError } from '../stores/notify';
import { profileParams, scopeParams, scopeStore } from '../stores/scope';
import {
  applyScopeFromQuery,
  readBool,
  readList,
  readNumber,
  readString,
  scopeSnapshot,
  useQuerySync,
} from '../utils/query';

const route = useRoute();
const router = useRouter();
const { sync } = useQuerySync();
applyScopeFromQuery(route.query);

type View = 'usage' | 'related' | 'args' | 'common';
const VIEWS: View[] = ['usage', 'related', 'args', 'common'];
const requested = readString(route.query.view) as View;
const view = ref<View>(VIEWS.includes(requested) ? requested : 'usage');
const apiName = ref(readString(route.query.api));
const apis = ref<string[]>(readList(route.query.apis));
const includeAmbiguous = ref(readBool(route.query.include_ambiguous, false));
const resolveKinds = ref<string[]>(readList(route.query.resolve_kinds));
const relationKinds = ref<string[]>(readList(route.query.relation_kinds));
const minArgs = ref<number | undefined>(
  route.query.min_args ? readNumber(route.query.min_args, 0) : undefined,
);
const maxArgs = ref<number | undefined>(
  route.query.max_args ? readNumber(route.query.max_args, 0) : undefined,
);
const advanced = ref(
  Boolean(
    route.query.include_ambiguous || route.query.resolve_kinds ||
    route.query.relation_kinds || route.query.min_args || route.query.max_args,
  ),
);
const loading = ref(false);
const loaded = ref(false);
const error = ref('');
const requestId = ref('');
const rows = ref<ApiInsightRow[]>([]);

const needsApi = computed(() => view.value === 'related' || view.value === 'args');

async function load(): Promise<void> {
  if (needsApi.value && !apiName.value.trim()) {
    notifyError(new Error(messages.value.apiInsight.apiRequired), messages.value.common.missingParam);
    return;
  }
  if (view.value === 'common' && !apiName.value.trim() && apis.value.length === 0) {
    notifyError(new Error(messages.value.apiInsight.apiRequired), messages.value.common.missingParam);
    return;
  }
  sync({
    view: view.value,
    api: apiName.value.trim(),
    apis: apis.value,
    include_ambiguous: includeAmbiguous.value,
    resolve_kinds: resolveKinds.value,
    relation_kinds: relationKinds.value,
    min_args: minArgs.value,
    max_args: maxArgs.value,
    limit: scopeStore.resultLimit,
    ...scopeSnapshot(),
  });
  loading.value = true;
  error.value = '';
  try {
    const { data } = await api('/api-insight', {
      params: {
        view: view.value,
        api: apiName.value.trim() || undefined,
        apis: apis.value,
        include_ambiguous: includeAmbiguous.value,
        resolve_kinds: resolveKinds.value,
        relation_kinds: relationKinds.value,
        min_args: minArgs.value,
        max_args: maxArgs.value,
        limit: scopeStore.resultLimit,
        ...scopeParams(),
        ...profileParams(),
      },
    });
    rows.value = data.items;
    loaded.value = true;
  } catch (err) {
    error.value = err instanceof ApiError ? err.message : messages.value.common.queryFailed;
    requestId.value = err instanceof ApiError ? err.requestId : '';
  } finally {
    loading.value = false;
  }
}

if (route.query.view || route.query.api || route.query.apis) void load();

function forwardFeedback(row: Row): void {
  // Rank and argument rows carry no entity id; open the form against the API
  // name as context so the caller can file feedback on that symbol.
  const api = field(row, 'api');
  void router.push({
    path: '/feedback',
    query: {
      entity_type: 'api_entity',
      body: typeof api === 'string' ? api : undefined,
    },
  });
}
</script>
