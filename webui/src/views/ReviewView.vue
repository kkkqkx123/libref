<template>
  <div class="libref-page">
    <PageHeader :title="messages.routes.review" :description="messages.review.description" />
    <div class="libref-card">
      <el-form :inline="true" @submit.prevent="applyFilters">
        <el-form-item :label="messages.review.colConfidence">
          <LibrefSelect v-model="confidence" clearable class="libref-w-160" @change="applyFilters">
            <el-option value="AMBIGUOUS" label="AMBIGUOUS" />
            <el-option value="INFERRED" label="INFERRED" />
            <el-option value="EXTRACTED" label="EXTRACTED" />
          </LibrefSelect>
        </el-form-item>
        <el-form-item :label="messages.common.search">
          <el-input
            v-model="keyword"
            :placeholder="messages.review.keywordPlaceholder"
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
      <EmptyState v-if="items.length === 0" :description="messages.review.empty" />
      <template v-else>
        <EmptyState v-if="filtered.length === 0" :description="messages.review.emptyFiltered" />
        <template v-else>
          <el-table :data="paged" stripe class="libref-w-full" @row-click="onRowClick">
            <el-table-column :label="messages.review.colEntity" width="90">
              <template #default="scope">
                <span class="libref-mono">#{{ (scope.row as ReviewItem).entity_id }}</span>
              </template>
            </el-table-column>
            <el-table-column :label="messages.review.colConfidence" width="130">
              <template #default="scope">
                <ConfidenceBadge :confidence="String((scope.row as ReviewItem).confidence || '')" />
              </template>
            </el-table-column>
            <el-table-column :label="messages.review.colCallee" min-width="180" show-overflow-tooltip>
              <template #default="scope">
                <span class="libref-mono">{{ (scope.row as ReviewItem).callee }}</span>
              </template>
            </el-table-column>
            <el-table-column :label="messages.review.caller" width="160" show-overflow-tooltip>
              <template #default="scope">{{ (scope.row as ReviewItem).caller || messages.common.unknown }}</template>
            </el-table-column>
            <el-table-column :label="messages.review.colLocation" min-width="180" show-overflow-tooltip>
              <template #default="scope">{{ locationOf(scope.row as ReviewItem) }}</template>
            </el-table-column>
            <el-table-column :label="messages.review.args" min-width="160" show-overflow-tooltip>
              <template #default="scope">{{ summaryOf(scope.row as ReviewItem) }}</template>
            </el-table-column>
            <el-table-column :label="messages.common.actions" width="240" fixed="right">
              <template #default="scope">
                <el-button link type="primary" size="small" @click.stop="openDetail(scope.row as ReviewItem)">
                  {{ messages.requests.detail }}
                </el-button>
                <el-button link type="success" size="small" :disabled="!canWrite" @click.stop="act(scope.row as ReviewItem, 'approve')">
                  {{ messages.review.approve }}
                </el-button>
                <el-button link type="warning" size="small" :disabled="!canWrite" @click.stop="act(scope.row as ReviewItem, 'conflict')">
                  {{ messages.review.conflict }}
                </el-button>
                <el-button link type="info" size="small" :disabled="!canWrite" @click.stop="act(scope.row as ReviewItem, 'reopen')">
                  {{ messages.review.reopen }}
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
      <template v-if="detail">
        <div class="libref-stack">
          <KeyValue :entries="detailEntries" />
          <h4>{{ messages.review.args }}</h4>
          <pre class="libref-pre libref-scroll-lg">{{ detailArgsText }}</pre>
        </div>
        <div class="libref-review-actions libref-inline-actions">
          <el-button type="success" size="small" :disabled="!canWrite" @click="act(detail, 'approve')">
            {{ messages.review.approve }}
          </el-button>
          <el-button type="warning" size="small" :disabled="!canWrite" @click="act(detail, 'conflict')">
            {{ messages.review.conflict }}
          </el-button>
          <el-button size="small" :disabled="!canWrite" @click="act(detail, 'reopen')">
            {{ messages.review.reopen }}
          </el-button>
        </div>
      </template>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import {
  ElButton, ElDrawer, ElForm, ElFormItem, ElInput, ElOption,
  ElPagination, ElTable, ElTableColumn,
} from 'element-plus';
import LibrefSelect from '../components/common/LibrefSelect.vue';
import { computed, ref } from 'vue';
import { useRoute } from 'vue-router';
import { api, ApiError } from '../api/client';
import type { JsonValue, ReviewItem } from '../api/types';
import ConfidenceBadge from '../components/common/ConfidenceBadge.vue';
import EmptyState from '../components/common/EmptyState.vue';
import ErrorState from '../components/common/ErrorState.vue';
import KeyValue, { type KeyValueEntry } from '../components/common/KeyValue.vue';
import LoadingPanel from '../components/common/LoadingPanel.vue';
import PageHeader from '../components/common/PageHeader.vue';
import { messages } from '../i18n';
import { useFormatters } from '../i18n/format';
import { hasScope } from '../stores/auth';
import { notifyError, notifySuccess } from '../stores/notify';
import { formatCell } from '../utils/format';
import { readNumber, readString, useQuerySync } from '../utils/query';
import { hasActiveTextSelection } from '../utils/selection';

// The review endpoint only takes a limit, so confidence/keyword filtering and
// paging happen client-side over one bounded fetch of the pending queue.
const FETCH_LIMIT = 500;
const CONFIDENCES = ['AMBIGUOUS', 'INFERRED', 'EXTRACTED'];

const route = useRoute();
const { sync } = useQuerySync();
const format = useFormatters();
const canWrite = computed(() => hasScope('review:write'));
const confidence = ref(
  CONFIDENCES.includes(readString(route.query.confidence).toUpperCase())
    ? readString(route.query.confidence).toUpperCase()
    : '',
);
const keyword = ref(readString(route.query.q));
const page = ref(Math.max(1, readNumber(route.query.page, 1)));
const size = ref(Math.min(50, Math.max(1, readNumber(route.query.size, 20))));
const loading = ref(false);
const error = ref('');
const requestId = ref('');
const items = ref<ReviewItem[]>([]);
const detailOpen = ref(false);
const detail = ref<ReviewItem | null>(null);

const filtered = computed(() => {
  const query = keyword.value.trim().toLowerCase();
  return items.value.filter((item) => {
    if (confidence.value && String(item.confidence || '').toUpperCase() !== confidence.value) return false;
    if (!query) return true;
    const haystack = [item.callee, item.caller, item.caller_file].join(' ').toLowerCase();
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
  detail.value
    ? `${messages.value.review.detailTitle} #${detail.value.entity_id}`
    : messages.value.review.detailTitle,
);

const detailArgsText = computed(() => {
  if (!detail.value) return '';
  try {
    return JSON.stringify(detail.value.args, null, 2) || messages.value.common.none;
  } catch {
    return String(detail.value.args);
  }
});

const detailEntries = computed<KeyValueEntry[]>(() => {
  const current = detail.value;
  if (!current) return [];
  const out: KeyValueEntry[] = [
    { label: messages.value.review.colEntity, value: String(current.entity_id) },
    { label: messages.value.review.colConfidence, value: String(current.confidence || '') },
    { label: messages.value.review.colCallee, value: current.callee || messages.value.common.unknown },
    {
      label: messages.value.review.caller,
      value: current.caller || messages.value.common.unknown,
    },
    { label: messages.value.review.colLocation, value: locationOf(current) },
    { label: messages.value.common.status, value: String(current.status || '') },
  ];
  const updated = format.dateTime(current.updated_at);
  if (updated) out.push({ label: messages.value.review.colUpdated, value: updated });
  return out;
});

function locationOf(item: ReviewItem): string {
  const file = item.caller_file || messages.value.common.unknown;
  if (item.line_start === null || item.line_start === undefined) return file;
  if (item.line_end === null || item.line_end === undefined || item.line_end === item.line_start) {
    return `${file}:${item.line_start}`;
  }
  return `${file}:${item.line_start}-${item.line_end}`;
}

function summaryOf(item: ReviewItem): string {
  return formatCell(item.args as JsonValue) || messages.value.common.none;
}

function applyFilters(): void {
  page.value = 1;
  syncPage();
}

function syncPage(): void {
  sync({
    confidence: confidence.value || undefined,
    q: keyword.value.trim() || undefined,
    page: page.value === 1 ? undefined : page.value,
    size: size.value === 20 ? undefined : size.value,
  });
}

// Row activation stands down after a drag selection: the mouseup ending a
// copy is also a row click, and opening the row would destroy the selection.
function onRowClick(row: ReviewItem): void {
  if (hasActiveTextSelection()) return;
  openDetail(row);
}

function openDetail(row: ReviewItem): void {
  detail.value = row;
  detailOpen.value = true;
}

function closeDetail(): void {
  detail.value = null;
}

async function reload(): Promise<void> {
  loading.value = true;
  error.value = '';
  try {
    const { data } = await api('/review', { params: { limit: FETCH_LIMIT } });
    items.value = data.items;
    if (detailOpen.value && detail.value) {
      const current = data.items.find((entry) => entry.entity_id === detail.value?.entity_id);
      detail.value = current || null;
      if (!current) detailOpen.value = false;
    }
  } catch (err) {
    error.value = err instanceof ApiError ? err.message : messages.value.common.loadFailed;
    requestId.value = err instanceof ApiError ? err.requestId : '';
  } finally {
    loading.value = false;
  }
}

async function act(item: ReviewItem, action: 'approve' | 'conflict' | 'reopen'): Promise<void> {
  try {
    await api('/review', {
      method: 'POST',
      body: { action, entity_id: item.entity_id, limit: FETCH_LIMIT },
    });
    notifySuccess(messages.value.review.processed);
    items.value = items.value.filter((entry) => entry.entity_id !== item.entity_id);
    if (detailOpen.value && detail.value?.entity_id === item.entity_id) detailOpen.value = false;
    if (paged.value.length === 0 && page.value > 1) page.value -= 1;
    syncPage();
  } catch (err) {
    notifyError(err, messages.value.review.failed);
    // A rejected transition means this row already moved on: trust the backend.
    if (err instanceof ApiError && err.status === 409) await reload();
  }
}

void reload();
</script>
