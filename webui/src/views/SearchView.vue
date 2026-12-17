<template>
  <div class="libref-page">
    <PageHeader :title="messages.routes.search" :description="messages.search.description" />
    <div class="libref-card">
      <el-form label-position="top" class="libref-filter-form" @submit.prevent="search">
        <el-form-item class="libref-span-all">
          <el-input
            v-model="query"
            :placeholder="messages.search.placeholder"
            clearable
            @keyup.enter="search"
          >
            <template #append>
              <el-button type="primary" :loading="loading" @click="search">{{ messages.common.search }}</el-button>
            </template>
          </el-input>
        </el-form-item>
        <ScopeFilter show-preset />
        <el-form-item>
          <LibrefSelect v-model="blockType" clearable :placeholder="messages.search.anyBlockType">
            <el-option v-for="item in BLOCK_TYPES" :key="item" :label="item" :value="item" />
          </LibrefSelect>
        </el-form-item>
        <el-form-item>
          <el-checkbox v-model="excludeDeprecated">{{ messages.search.excludeDeprecated }}</el-checkbox>
        </el-form-item>
        <el-form-item>
          <el-checkbox v-model="alignedOnly">{{ messages.search.alignedOnly }}</el-checkbox>
        </el-form-item>
        <el-form-item>
          <el-checkbox v-model="suggest">{{ messages.search.suggest }}</el-checkbox>
        </el-form-item>
        <el-form-item>
          <el-checkbox v-model="debug">{{ messages.search.debug }}</el-checkbox>
        </el-form-item>
        <el-form-item>
          <el-checkbox v-model="scopeStore.includePrerelease">{{ messages.common.includePrerelease }}</el-checkbox>
        </el-form-item>
      </el-form>
    </div>
    <LoadingPanel v-if="loading" />
    <ErrorState v-else-if="error" :message="error" :request-id="requestId" @retry="search" />
    <template v-else-if="searched">
      <DegradedBanner
        :degraded="result?.degraded || false"
        :reasons="result?.reasons || []"
        :answerable="result?.answerable"
        :answerability="result?.answerability"
      />
      <p v-if="result?.cross_lingual" class="libref-muted">{{ messages.search.crossLingual }}</p>
      <div v-if="debugStages.length > 0" class="libref-card">
        <h4>{{ messages.search.debugTitle }}</h4>
        <RowTable :rows="debugStages" :columns="DEBUG_COLUMNS" />
      </div>
      <EmptyState v-if="(result?.items.length || 0) === 0" :description="messages.search.empty" />
      <SearchResultList v-else :items="result?.items || []" @open-read="openRead" @open-answer="openAnswer" />
      <div v-if="(result?.suggestions?.length || 0) > 0" class="libref-card">
        <h4>{{ messages.search.suggestions }}</h4>
        <RowTable :rows="result?.suggestions || []" :columns="SUGGESTION_COLUMNS" />
        <p v-if="result?.suggest_error" class="libref-muted libref-mt-2">{{ result.suggest_error }}</p>
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
import { ElButton, ElCheckbox, ElForm, ElFormItem, ElInput, ElOption } from 'element-plus';
import LibrefSelect from '../components/common/LibrefSelect.vue';
import { computed, ref } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { api, ApiError } from '../api/client';
import type { ColumnKey, DiscoveryCandidate, SearchItem, SearchResponse } from '../api/types';
import ScopeFilter from '../components/business/ScopeFilter.vue';
import SearchResultList from '../components/business/SearchResultList.vue';
import DegradedBanner from '../components/common/DegradedBanner.vue';
import EmptyState from '../components/common/EmptyState.vue';
import ErrorState from '../components/common/ErrorState.vue';
import LoadingPanel from '../components/common/LoadingPanel.vue';
import PageHeader from '../components/common/PageHeader.vue';
import { messages } from '../i18n';
import RowTable from '../components/common/RowTable.vue';
import { scopeParams, scopeStore, type SearchPreset } from '../stores/scope';
import { applyScopeFromQuery, readBool, readNumber, readString, scopeSnapshot, useQuerySync } from '../utils/query';

const BLOCK_TYPES = ['narrative', 'example', 'params', 'warning', 'changelog'] as const;

// Suggestions are discovery candidates; the table shows the triage fields only.
const SUGGESTION_COLUMNS: readonly ColumnKey<DiscoveryCandidate>[] = [
  'name',
  'version',
  'ecosystem',
  'popularity',
  'docs_url',
];

const route = useRoute();
const router = useRouter();
const { sync } = useQuerySync();

applyScopeFromQuery(route.query);
const preset = readString(route.query.preset);
if (preset === 'precise' || preset === 'balanced' || preset === 'thorough') {
  scopeStore.preset = preset as SearchPreset;
}
if (route.query.limit) scopeStore.limit = Math.min(100, Math.max(1, readNumber(route.query.limit, scopeStore.limit)));
if (route.query.include_prerelease !== undefined) {
  scopeStore.includePrerelease = readBool(route.query.include_prerelease, false);
}

const query = ref(readString(route.query.query));
const blockType = ref(readString(route.query.block_type));
const excludeDeprecated = ref(readBool(route.query.exclude_deprecated, false));
const alignedOnly = ref(readBool(route.query.aligned_only, false));
const suggest = ref(readBool(route.query.suggest, false));
const debug = ref(readBool(route.query.debug, false));
const loading = ref(false);
const searched = ref(false);
const error = ref('');
const requestId = ref('');
const result = ref<SearchResponse | null>(null);

interface DebugStageRow {
  stage: string;
  count: number;
}
const DEBUG_COLUMNS = ['stage', 'count'] as const;

const debugStages = computed<DebugStageRow[]>(() => {
  const stages = (result.value?.debug as { stages?: Record<string, unknown> } | null | undefined)
    ?.stages;
  if (!stages) return [];
  return Object.entries(stages)
    .filter(([, v]) => Array.isArray(v))
    .map(([stage, v]) => ({ stage, count: (v as unknown[]).length }));
});

async function search(): Promise<void> {
  if (!query.value.trim()) return;
  sync({
    query: query.value.trim(),
    block_type: blockType.value || undefined,
    exclude_deprecated: excludeDeprecated.value,
    aligned_only: alignedOnly.value,
    suggest: suggest.value,
    debug: debug.value || undefined,
    preset: scopeStore.preset,
    limit: scopeStore.limit,
    include_prerelease: scopeStore.includePrerelease,
    ...scopeSnapshot(),
  });
  loading.value = true;
  error.value = '';
  try {
    const { data } = await api('/search', {
      params: {
        query: query.value.trim(),
        ...scopeParams(),
        limit: scopeStore.limit,
        preset: scopeStore.preset,
        block_type: blockType.value || undefined,
        exclude_deprecated: excludeDeprecated.value,
        aligned_only: alignedOnly.value,
        suggest: suggest.value,
        debug: debug.value || undefined,
        include_prerelease: scopeStore.includePrerelease,
      },
    });
    result.value = data;
    searched.value = true;
  } catch (err) {
    error.value = err instanceof ApiError ? err.message : messages.value.search.failed;
    requestId.value = err instanceof ApiError ? err.requestId : '';
  } finally {
    loading.value = false;
  }
}

function openRead(item: SearchItem): void {
  void router.push({
    path: '/reader',
    query: {
      url: item.url,
      library: item.library || undefined,
      version: item.version || undefined,
      ecosystem: scopeStore.ecosystem || undefined,
    },
  });
}

function openAnswer(item: SearchItem): void {
  void router.push({
    path: '/answer',
    query: {
      query: query.value,
      library: item.library || undefined,
      version: item.version || undefined,
    },
  });
}

if (query.value) void search();
</script>
