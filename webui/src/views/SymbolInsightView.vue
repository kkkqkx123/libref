<template>
  <div class="libref-page">
    <PageHeader :title="messages.routes.symbols" :description="messages.symbolInsight.description" />
    <div class="libref-card">
      <el-form @submit.prevent="load">
        <el-form-item :label="messages.common.view">
          <el-radio-group v-model="view">
            <el-radio-button value="detail">{{ messages.symbolInsight.detail }}</el-radio-button>
            <el-radio-button value="file">{{ messages.symbolInsight.file }}</el-radio-button>
            <el-radio-button value="children">{{ messages.symbolInsight.children }}</el-radio-button>
            <el-radio-button value="signature">{{ messages.symbolInsight.signature }}</el-radio-button>
            <el-radio-button value="resolve">{{ messages.symbolInsight.resolve }}</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="API">
          <el-input v-model="apiName" clearable  :placeholder="messages.symbolInsight.single" class="libref-w-280"/>
        </el-form-item>
        <el-form-item :label="messages.apiInsight.multipleApis">
          <TagInput v-model="apis"  :placeholder="messages.common.tagPlaceholder" />
        </el-form-item>
        <ScopeFilter show-limit show-profile />
        <el-form-item>
          <el-button type="primary" :loading="loading" @click="load">{{ messages.common.query }}</el-button>
        </el-form-item>
      </el-form>
    </div>
    <LoadingPanel v-if="loading" />
    <ErrorState v-else-if="error" :message="error" :request-id="requestId" @retry="load" />
    <template v-else-if="loaded">
      <EmptyState v-if="rows.length === 0" :description="messages.symbolInsight.empty" />
      <template v-else>
        <RowTable
          :rows="rows"
          :columns="columns"
          :inspect-label="messages.common.verifyCalls"
          @inspect="forwardCalls"
        />
        <div class="libref-pager">
          <el-button :disabled="offset === 0" @click="page(-1)">{{ messages.common.previous }}</el-button>
          <span class="libref-muted">{{ messages.common.offset(offset) }}</span>
          <el-button :disabled="rows.length < scopeStore.resultLimit" @click="page(1)">{{ messages.common.next }}</el-button>
        </div>
      </template>
    </template>
  </div>
</template>

<script setup lang="ts">
import { ElButton, ElForm, ElFormItem, ElInput, ElRadioButton, ElRadioGroup } from 'element-plus';
import { computed, ref } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { api, ApiError } from '../api/client';
import { field, type ColumnKey, type Row, type SymbolInsightRow } from '../api/types';
import ScopeFilter from '../components/business/ScopeFilter.vue';
import EmptyState from '../components/common/EmptyState.vue';
import ErrorState from '../components/common/ErrorState.vue';
import LoadingPanel from '../components/common/LoadingPanel.vue';
import PageHeader from '../components/common/PageHeader.vue';
import { messages } from '../i18n';
import RowTable from '../components/common/RowTable.vue';
import TagInput from '../components/common/TagInput.vue';
import { profileParams, scopeParams, scopeStore } from '../stores/scope';
import {
  applyScopeFromQuery,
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

function forwardCalls(row: Row): void {
  const api = field(row, 'qualified_name') || field(row, 'api');
  void router.push({
    path: '/insights/calls',
    query: { view: 'callee', api: typeof api === 'string' ? api : undefined },
  });
}

type View = 'detail' | 'file' | 'children' | 'signature' | 'resolve';
const VIEWS: View[] = ['detail', 'file', 'children', 'signature', 'resolve'];

// Each view renders a different row shape; the column set names the fields the
// table is allowed to show, and every name is checked against the row union.
const COLUMNS: Record<View, readonly ColumnKey<SymbolInsightRow>[]> = {
  detail: ['qualified_name', 'kind', 'signature', 'file', 'line_start', 'line_end', 'return_type', 'has_doc'],
  file: ['qualified_name', 'kind', 'line_start', 'line_end'],
  children: ['qualified_name', 'kind', 'line_start', 'line_end'],
  signature: ['api', 'kind', 'signature', 'return_type'],
  resolve: ['qualified_name', 'kind', 'file'],
};
const requested = readString(route.query.view) as View;
const view = ref<View>(VIEWS.includes(requested) ? requested : 'detail');
const columns = computed(() => COLUMNS[view.value]);
const apiName = ref(readString(route.query.api));
const apis = ref<string[]>(readList(route.query.apis));
const offset = ref(readNumber(route.query.offset, 0));
const loading = ref(false);
const loaded = ref(false);
const error = ref('');
const requestId = ref('');
const rows = ref<SymbolInsightRow[]>([]);

async function load(): Promise<void> {
  sync({
    view: view.value,
    api: apiName.value.trim() || undefined,
    apis: apis.value,
    limit: scopeStore.resultLimit,
    offset: offset.value,
    ...scopeSnapshot(),
  });
  loading.value = true;
  error.value = '';
  try {
    const { data } = await api('/symbol-insight', {
      params: {
        view: view.value,
        api: apiName.value.trim() || undefined,
        apis: apis.value,
        ...scopeParams(),
        ...profileParams(),
        limit: scopeStore.resultLimit,
        offset: offset.value,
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

function page(direction: number): void {
  offset.value = Math.max(0, offset.value + direction * scopeStore.resultLimit);
  void load();
}

if (route.query.view || route.query.api || route.query.apis) void load();
</script>

<style scoped>
.libref-pager {
  display: flex;
  gap: var(--sp-3);
  align-items: center;
  margin-top: var(--sp-3);
}
</style>
