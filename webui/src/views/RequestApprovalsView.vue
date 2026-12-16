<template>
  <div class="libref-page">
    <PageHeader :title="messages.routes.requestApprovals" :description="messages.requests.approvalDescription" />
    <div class="libref-card">
      <el-form :inline="true" @submit.prevent="applyFilters">
        <el-form-item :label="messages.common.kind">
          <LibrefSelect v-model="kind" clearable class="libref-w-160" @change="applyFilters">
            <el-option value="repo" :label="messages.common.repo" />
            <el-option value="docs" :label="messages.common.docs" />
          </LibrefSelect>
        </el-form-item>
        <el-form-item :label="messages.common.search">
          <el-input
            v-model="keyword"
            :placeholder="messages.requests.keywordPlaceholder"
            clearable
            class="libref-w-260"
            @keyup.enter="applyFilters"
            @clear="applyFilters"
          />
        </el-form-item>
        <el-form-item>
          <el-button @click="reload">{{ messages.common.refresh }}</el-button>
        </el-form-item>
      </el-form>
    </div>
    <LoadingPanel v-if="loading && items.length === 0" />
    <ErrorState v-else-if="error" :message="error" :request-id="requestId" @retry="reload" />
    <template v-else>
      <EmptyState v-if="items.length === 0" :description="messages.requests.emptyApprovals">
        <el-button type="primary" @click="goSubmit">{{ messages.requests.goSubmit }}</el-button>
      </EmptyState>
      <template v-else>
        <EmptyState v-if="filtered.length === 0" :description="messages.requests.emptyFiltered" />
        <template v-else>
          <el-table :data="paged" stripe class="libref-w-full" @row-click="onRowClick">
            <el-table-column prop="id" label="ID" width="80">
              <template #default="scope">
                <span class="libref-mono">#{{ scope.row.id }}</span>
              </template>
            </el-table-column>
            <el-table-column prop="kind" :label="messages.common.kind" width="100" />
            <el-table-column :label="messages.common.library" min-width="140" show-overflow-tooltip>
              <template #default="scope">{{ libraryOf(scope.row as IndexRequest) }}</template>
            </el-table-column>
            <el-table-column :label="messages.common.version" width="130" show-overflow-tooltip>
              <template #default="scope">{{ versionOf(scope.row as IndexRequest) }}</template>
            </el-table-column>
            <el-table-column :label="messages.requests.colTarget" min-width="180" show-overflow-tooltip>
              <template #default="scope">
                <span class="libref-mono">{{ scope.row.target }}</span>
              </template>
            </el-table-column>
            <el-table-column :label="messages.requests.colRequester" width="140" show-overflow-tooltip>
              <template #default="scope">{{ scope.row.requester || messages.common.unknown }}</template>
            </el-table-column>
            <el-table-column :label="messages.requests.colCreated" width="180">
              <template #default="scope">{{ format.dateTime(scope.row.created_at) }}</template>
            </el-table-column>
            <el-table-column :label="messages.requests.source" width="160" show-overflow-tooltip>
              <template #default="scope">{{ scope.row.source || messages.common.none }}</template>
            </el-table-column>
            <el-table-column :label="messages.common.actions" width="220" fixed="right">
              <template #default="scope">
                <el-button link type="primary" size="small" @click.stop="openDetail(scope.row as IndexRequest)">
                  {{ messages.requests.detail }}
                </el-button>
                <el-button link type="success" size="small" @click.stop="act(scope.row as IndexRequest, 'approve')">
                  {{ messages.requests.approve }}
                </el-button>
                <el-button link type="warning" size="small" @click.stop="act(scope.row as IndexRequest, 'reject')">
                  {{ messages.requests.reject }}
                </el-button>
              </template>
            </el-table-column>
          </el-table>
          <el-pagination
            v-model:current-page="page"
            v-model:page-size="size"
            :total="filtered.length"
            :page-sizes="[10, 20, 50]"
            layout="total, sizes, prev, pager, next"
            class="libref-mt-2"
            @change="syncPage"
          />
        </template>
      </template>
    </template>

    <el-drawer v-model="detailOpen" :title="detailTitle" size="var(--dialog-lg)" @closed="closeDetail">
      <LoadingPanel v-if="detailLoading" />
      <template v-else-if="detail">
        <div class="libref-stack">
          <h4>{{ messages.requests.sectionBasic }}</h4>
          <KeyValue :entries="basicEntries" />
          <h4>{{ messages.requests.sectionSource }}</h4>
          <KeyValue :entries="sourceEntries" />
          <h4>{{ messages.requests.sectionFilter }}</h4>
          <KeyValue :entries="filterEntries" />
          <h4>{{ messages.requests.sectionOptions }}</h4>
          <KeyValue :entries="optionEntries" />
          <h4>{{ messages.requests.sectionMeta }}</h4>
          <KeyValue :entries="metaEntries" />
          <details>
            <summary>{{ messages.requests.rawParams }}</summary>
            <pre class="libref-pre libref-scroll-lg libref-mt-2">{{ detailText }}</pre>
          </details>
        </div>
        <div class="libref-review-actions libref-inline-actions">
          <el-button type="success" size="small" @click="act(detail, 'approve')">
            {{ messages.requests.approve }}
          </el-button>
          <el-button type="warning" size="small" @click="act(detail, 'reject')">
            {{ messages.requests.reject }}
          </el-button>
        </div>
      </template>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import {
  ElButton, ElDrawer, ElForm, ElFormItem, ElInput, ElOption, ElPagination,
  ElTable, ElTableColumn, ElMessageBox,
} from 'element-plus';
import LibrefSelect from '../components/common/LibrefSelect.vue';
import { computed, ref } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { api, ApiError } from '../api/client';
import type { IndexRequest, JsonValue } from '../api/types';
import EmptyState from '../components/common/EmptyState.vue';
import ErrorState from '../components/common/ErrorState.vue';
import KeyValue, { type KeyValueEntry } from '../components/common/KeyValue.vue';
import LoadingPanel from '../components/common/LoadingPanel.vue';
import PageHeader from '../components/common/PageHeader.vue';
import { messages } from '../i18n';
import { useFormatters } from '../i18n/format';
import { notifyError, notifySuccess } from '../stores/notify';
import { formatCell } from '../utils/format';
import { readNumber, readString, useQuerySync } from '../utils/query';
import { hasActiveTextSelection } from '../utils/selection';

// The pending endpoint only takes a limit, so kind/keyword filtering and
// paging happen client-side over one bounded fetch of the approval queue.
const FETCH_LIMIT = 200;

const route = useRoute();
const router = useRouter();
const { sync } = useQuerySync();
const format = useFormatters();

const items = ref<IndexRequest[]>([]);
const loading = ref(false);
const error = ref('');
const requestId = ref('');
const kind = ref(['repo', 'docs'].includes(readString(route.query.kind)) ? readString(route.query.kind) : '');
const keyword = ref(readString(route.query.q));
const page = ref(Math.max(1, readNumber(route.query.page, 1)));
const size = ref(Math.min(50, Math.max(1, readNumber(route.query.size, 20))));
const detailOpen = ref(false);
const detailLoading = ref(false);
const detail = ref<IndexRequest | null>(null);

const filtered = computed(() => {
  const query = keyword.value.trim().toLowerCase();
  return items.value.filter((item) => {
    if (kind.value && item.kind !== kind.value) return false;
    if (!query) return true;
    const haystack = [
      item.target,
      item.requester,
      item.source,
      libraryOf(item),
      versionOf(item),
    ].join(' ').toLowerCase();
    return haystack.includes(query);
  });
});

const paged = computed(() => {
  const totalPages = Math.max(1, Math.ceil(filtered.value.length / size.value));
  if (page.value > totalPages) page.value = totalPages;
  const start = (page.value - 1) * size.value;
  return filtered.value.slice(start, start + size.value);
});

const detailTitle = computed(() =>
  detail.value ? `${messages.value.requests.detailTitle} #${detail.value.id}` : messages.value.requests.detailTitle,
);

const detailText = computed(() =>
  detail.value ? JSON.stringify(detail.value.params, null, 2) : '',
);

function libraryOf(item: IndexRequest): string {
  return item.params?.library || '';
}

function versionOf(item: IndexRequest): string {
  return item.params?.version || '';
}

function textOf(value: JsonValue): string {
  if (value === null || value === undefined) return messages.value.common.none;
  if (typeof value === 'boolean') return value ? messages.value.common.yes : messages.value.common.no;
  const text = formatCell(value);
  return text || messages.value.common.none;
}

// One-level flattening keeps nested option bags readable without raw JSON.
function flatOf(value: JsonValue): string {
  if (value !== null && typeof value === 'object' && !Array.isArray(value)) {
    const parts = Object.entries(value as Record<string, JsonValue>)
      .filter(([, entry]) => entry !== null && entry !== undefined && entry !== '' && !(Array.isArray(entry) && entry.length === 0))
      .map(([key, entry]) => `${key}: ${formatCell(entry)}`);
    if (parts.length > 0) return parts.join('; ');
  }
  return textOf(value);
}

function entry(label: string, value: JsonValue): KeyValueEntry | null {
  if (value === null || value === undefined || value === '') return null;
  if (Array.isArray(value) && value.length === 0) return null;
  return { label, value: textOf(value) };
}

function entriesOf(list: Array<KeyValueEntry | null>): KeyValueEntry[] {
  return list.filter((item): item is KeyValueEntry => item !== null);
}

const basicEntries = computed<KeyValueEntry[]>(() => {
  const current = detail.value;
  if (!current) return [];
  return entriesOf([
    { label: 'ID', value: String(current.id) },
    { label: messages.value.common.kind, value: current.kind },
    entry(messages.value.common.library, current.params?.library ?? ''),
    entry(messages.value.common.version, current.params?.version ?? ''),
    entry(messages.value.common.ecosystem, current.params?.ecosystem ?? null),
    entry(messages.value.requests.colTarget, current.target),
    entry(messages.value.requests.colRequester, current.requester),
    entry(messages.value.requests.colCreated, format.dateTime(current.created_at)),
  ]);
});

const sourceEntries = computed<KeyValueEntry[]>(() => {
  const current = detail.value;
  if (!current) return [];
  const params = current.params;
  return entriesOf([
    entry(messages.value.requests.source, current.source),
    entry(messages.value.requests.startUrl, params?.start_url ?? null),
    entry(messages.value.ingest.probeRepoSubdir, params?.subdir ?? null),
    entry(messages.value.requests.sourceRole, params?.source_role ?? null),
  ]);
});

const filterEntries = computed<KeyValueEntry[]>(() => {
  const current = detail.value;
  if (!current) return [];
  const params = current.params;
  return entriesOf([
    entry(messages.value.requests.onlyFiles, (params?.only_files ?? null) as JsonValue),
    entry(messages.value.requests.excludePatterns, (params?.exclude_patterns ?? null) as JsonValue),
    params?.target_filter
      ? { label: messages.value.requests.targetFilter, value: flatOf(params.target_filter as JsonValue) }
      : null,
    params?.scope ? { label: messages.value.requests.scope, value: flatOf(params.scope as JsonValue) } : null,
  ]);
});

const optionEntries = computed<KeyValueEntry[]>(() => {
  const current = detail.value;
  if (!current) return [];
  const params = current.params;
  const maxPages = params?.max_pages ?? null;
  const maxFiles = params?.max_files ?? null;
  return entriesOf([
    maxPages === null ? null : { label: messages.value.ingest.maxPages, value: String(maxPages) },
    maxFiles === null ? null : { label: messages.value.requests.maxFiles, value: String(maxFiles) },
    { label: messages.value.requests.prefilter, value: params?.prefilter ? messages.value.common.yes : messages.value.common.no },
    { label: messages.value.requests.update, value: params?.update ? messages.value.common.yes : messages.value.common.no },
    { label: messages.value.requests.fresh, value: params?.fresh ? messages.value.common.yes : messages.value.common.no },
  ]);
});

const metaEntries = computed<KeyValueEntry[]>(() => {
  const current = detail.value;
  if (!current) return [];
  return entriesOf([
    entry(messages.value.requests.metaDedupe, current.dedupe_key),
    current.approved_by === null || current.approved_by === undefined
      ? null
      : { label: messages.value.requests.metaApprover, value: String(current.approved_by) },
    current.job_id === null || current.job_id === undefined
      ? null
      : { label: messages.value.requests.job, value: String(current.job_id) },
    entry(messages.value.requests.metaRejectReason, current.reject_reason || null),
    entry(messages.value.jobs.error, current.error || null),
  ]);
});

function applyFilters(): void {
  page.value = 1;
  syncPage();
}

function syncPage(): void {
  sync({
    kind: kind.value || undefined,
    q: keyword.value.trim() || undefined,
    page: page.value === 1 ? undefined : page.value,
    size: size.value === 20 ? undefined : size.value,
  });
}

function goSubmit(): void {
  void router.push({ path: '/requests' });
}

async function reload(): Promise<void> {
  loading.value = true;
  error.value = '';
  try {
    const { data } = await api('/index-requests/pending', {
      params: { limit: FETCH_LIMIT },
    });
    items.value = data.items;
  } catch (err) {
    error.value = err instanceof ApiError ? err.message : messages.value.common.loadFailed;
    requestId.value = err instanceof ApiError ? err.requestId : '';
  } finally {
    loading.value = false;
  }
}

// Row activation stands down after a drag selection: the mouseup ending a
// copy is also a row click, and opening the row would destroy the selection.
function onRowClick(row: IndexRequest): void {
  if (hasActiveTextSelection()) return;
  void openDetail(row);
}

async function openDetail(row: IndexRequest): Promise<void> {
  detail.value = null;
  detailOpen.value = true;
  detailLoading.value = true;
  try {
    const { data } = await api('/index-requests/{request_id}', {
      pathParams: { request_id: row.id },
    });
    detail.value = data;
  } catch (err) {
    notifyError(err, messages.value.requests.detailFailed);
    detailOpen.value = false;
  } finally {
    detailLoading.value = false;
  }
}

function closeDetail(): void {
  detail.value = null;
}

async function act(item: IndexRequest, action: 'approve' | 'reject'): Promise<void> {
  let reason = '';
  if (action === 'reject') {
    try {
      const answer = await ElMessageBox.prompt(
        messages.value.requests.reasonPrompt,
        messages.value.requests.reject,
        { inputPattern: /\S+/, inputErrorMessage: messages.value.requests.reasonRequired },
      );
      reason = answer.value;
    } catch {
      return;
    }
  }
  try {
    if (action === 'approve') {
      await api('/index-requests/{request_id}/approve', {
        method: 'POST',
        pathParams: { request_id: item.id },
      });
    } else {
      await api('/index-requests/{request_id}/reject', {
        method: 'POST',
        pathParams: { request_id: item.id },
        body: { reason },
      });
    }
    notifySuccess(messages.value.requests.processed);
    if (detailOpen.value && detail.value?.id === item.id) detailOpen.value = false;
    await reload();
  } catch (err) {
    notifyError(err, messages.value.requests.failed);
    if (err instanceof ApiError && err.status === 409) await reload();
  }
}

void reload();
</script>
