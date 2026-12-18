<template>
  <div class="libref-page">
    <PageHeader :title="messages.routes.catalog" :description="messages.catalog.description" />
    <div class="libref-card">
      <el-form label-position="top" class="libref-filter-form" @submit.prevent>
        <el-form-item :label="messages.common.ecosystem">
          <EcosystemSelect v-model="ecosystem" :options="catalogEcosystems" :placeholder="messages.common.allEcosystems" @change="onEcosystemChange"/>
        </el-form-item>
        <el-form-item>
          <el-button type="primary" @click="reload">{{ messages.common.refresh }}</el-button>
        </el-form-item>
      </el-form>
    </div>
    <LoadingPanel v-if="loading && filteredLibraries.length === 0" />
    <ErrorState v-else-if="error" :message="error" :request-id="requestId" @retry="reload" />
    <template v-else>
      <EmptyState v-if="filteredLibraries.length === 0" :description="messages.catalog.empty" />
      <el-table v-else :data="pagedLibraries" stripe @row-click="onLibraryRowClick" class="libref-w-full">
        <el-table-column prop="name" :label="messages.catalog.library" />
        <el-table-column prop="ecosystem" :label="messages.common.ecosystem" width="120" />
        <el-table-column prop="versions" :label="messages.catalog.versions" width="100" />
        <el-table-column prop="description" :label="messages.catalog.descriptionCol" show-overflow-tooltip />
        <el-table-column :label="messages.common.actions" width="240">
          <template #default="scope">
            <div class="libref-inline-actions">
              <el-button link type="primary" size="small" @click.stop="drill(asLibrary(scope.row), 'search')">{{ messages.common.search }}</el-button>
              <el-button link type="primary" size="small" @click.stop="drill(asLibrary(scope.row), 'answer')">{{ messages.common.answer }}</el-button>
              <el-dropdown @command="(path: string) => drillInsight(asLibrary(scope.row), path)">
                <el-button link type="primary" size="small" @click.stop>{{ messages.catalog.insights }}</el-button>
                <template #dropdown>
                  <el-dropdown-menu>
                    <el-dropdown-item command="/insights/api">{{ messages.nav.apiInsight }}</el-dropdown-item>
                    <el-dropdown-item command="/insights/calls">{{ messages.nav.calls }}</el-dropdown-item>
                    <el-dropdown-item command="/insights/patterns">{{ messages.nav.patterns }}</el-dropdown-item>
                    <el-dropdown-item command="/insights/doc">{{ messages.nav.docInsight }}</el-dropdown-item>
                  </el-dropdown-menu>
                </template>
              </el-dropdown>
            </div>
          </template>
        </el-table-column>
        <el-table-column width="48" align="center">
          <template #default="scope">
            <el-button
              link
              size="small"
              class="libref-expand-toggle"
              :aria-expanded="isExpanded(asLibrary(scope.row))"
              :aria-label="isExpanded(asLibrary(scope.row)) ? messages.catalog.collapseVersions : messages.catalog.viewVersions"
              @click.stop="toggleVersions(asLibrary(scope.row))"
            >
              <el-icon>
                <ArrowDown :class="['libref-expand-icon', { 'libref-expand-icon--open': isExpanded(asLibrary(scope.row)) }]" />
              </el-icon>
            </el-button>
          </template>
        </el-table-column>
      </el-table>
      <el-pagination
        v-if="filteredLibraries.length > 0"
        v-model:current-page="page"
        v-model:page-size="size"
        :total="filteredLibraries.length"
        :page-sizes="[10, 20, 50]"
        layout="total, sizes, prev, pager, next"
        class="libref-mt-2"
        @change="onPageChange"
      />
      <template v-if="expandedKey && currentVersions.length > 0">
        <div class="libref-stack-sm">
        <div class="libref-card-head">
          <span class="libref-muted">{{ messages.catalog.versionsOf(expandedLibrary?.name || '', currentVersions.length) }}</span>
          <el-checkbox v-model="stableOnly">{{ messages.catalog.stableOnly }}</el-checkbox>
        </div>
        <EmptyState v-if="visibleVersions.length === 0" :description="messages.catalog.onlyPrerelease" />
        <el-table v-else :data="visibleVersions" stripe class="libref-w-full">
          <el-table-column prop="version" :label="messages.common.version">
            <template #default="scope">
              <span class="libref-mono">{{ scope.row.version }}</span>
              <el-tag v-if="scope.row.prerelease" size="small" type="warning" class="libref-prerelease-tag">
                {{ messages.catalog.prerelease }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="ecosystem" :label="messages.common.ecosystem" width="120" />
          <el-table-column prop="pages" :label="messages.catalog.pages" width="100" />
          <el-table-column prop="registry_confirmed" :label="messages.catalog.registryConfirmed" width="140">
            <template #default="scope">{{ scope.row.registry_confirmed ? messages.common.yes : messages.common.no }}</template>
          </el-table-column>
          <el-table-column :label="messages.common.actions" width="360">
            <template #default="scope">
              <div class="libref-inline-actions">
                <el-button
                  link
                  type="primary"
                  size="small"
                  :disabled="scope.row.pages === 0"
                  @click.stop="openPages(asVersion(scope.row))"
                >
                  {{ messages.catalog.viewPages }}
                </el-button>
                <el-button
                  link
                  type="primary"
                  size="small"
                  @click.stop="openDeps(asVersion(scope.row))"
                >
                  {{ messages.catalog.viewDeps }}
                </el-button>
                <el-button
                  link
                  type="primary"
                  size="small"
                  @click.stop="openLinkStats(asVersion(scope.row))"
                >
                  {{ messages.catalog.viewLinkStats }}
                </el-button>
              </div>
            </template>
          </el-table-column>
        </el-table>
        </div>
      </template>
    </template>

    <el-dialog v-model="pagesOpen" :title="pagesTitle" width="var(--dialog-md)" @closed="resetPages">
      <LoadingPanel v-if="pagesLoading" />
      <ErrorState v-else-if="pagesError" :message="pagesError" :request-id="pagesRequestId" @retry="loadPages" />
      <template v-else>
        <EmptyState v-if="pageRows.length === 0" :description="messages.catalog.pagesEmpty" />
        <el-table v-else :data="pageRows" stripe @row-click="onPageRowClick" class="libref-w-full">
          <el-table-column prop="title" :label="messages.catalog.pageTitle" show-overflow-tooltip>
            <template #default="scope">{{ scope.row.title || scope.row.url }}</template>
          </el-table-column>
          <el-table-column prop="chunks" :label="messages.catalog.pageChunks" width="100" />
          <el-table-column :label="messages.common.actions" width="120">
            <template #default="scope">
              <el-button link type="primary" size="small" @click.stop="openPage(scope.row)">
                {{ messages.catalog.openInReader }}
              </el-button>
            </template>
          </el-table-column>
        </el-table>
        <div v-if="pageTotal > pageLimit" class="libref-pager">
          <el-button size="small" :disabled="pageOffset === 0" @click="pageBy(-1)">
            {{ messages.catalog.previousPage }}
          </el-button>
          <span class="libref-muted">{{ messages.catalog.pageRange(pageOffset + 1, Math.min(pageOffset + pageLimit, pageTotal), pageTotal) }}</span>
          <el-button size="small" :disabled="pageOffset + pageLimit >= pageTotal" @click="pageBy(1)">
            {{ messages.catalog.nextPage }}
          </el-button>
        </div>
      </template>
    </el-dialog>

    <el-dialog v-model="depsOpen" :title="depsTitle" width="var(--dialog-lg)" @closed="resetDeps">
      <div class="libref-stack">
      <el-form :inline="true" @submit.prevent="loadDeps">
        <el-form-item :label="messages.catalog.depEcosystem">
          <EcosystemSelect v-model="depEcosystem" :options="depEcosystems" :placeholder="messages.common.allEcosystems" @change="loadDeps" class="libref-w-160" />
        </el-form-item>
      </el-form>
      <LoadingPanel v-if="depsLoading" />
      <ErrorState v-else-if="depsError" :message="depsError" :request-id="depsRequestId" @retry="loadDeps" />
      <template v-else>
        <EmptyState v-if="depsRows.length === 0" :description="messages.catalog.depsEmpty" />
        <el-table v-else :data="depsRows" stripe class="libref-w-full">
          <el-table-column prop="ecosystem" :label="messages.common.ecosystem" width="120" />
          <el-table-column prop="name" :label="messages.common.name" />
          <el-table-column prop="req" :label="messages.catalog.depRequirement" />
          <el-table-column prop="source_file" :label="messages.catalog.depSourceFile" show-overflow-tooltip />
        </el-table>
      </template>
      </div>
    </el-dialog>

    <el-dialog v-model="linkStatsOpen" :title="linkStatsTitle" width="var(--dialog-lg)" @closed="resetLinkStats">
      <LoadingPanel v-if="linkStatsLoading" />
      <ErrorState v-else-if="linkStatsError" :message="linkStatsError" :request-id="linkStatsRequestId" @retry="loadLinkStats" />
      <template v-else>
        <KeyValue :entries="linkStatsSummary" />
        <EmptyState v-if="linkStatsRows.length === 0" :description="messages.catalog.linkStatsEmpty" />
        <RowTable v-else :rows="linkStatsRows" :columns="LINK_COLUMNS" />
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ArrowDown } from '@element-plus/icons-vue';
import { ElButton, ElCheckbox, ElDialog, ElDropdown, ElDropdownItem, ElDropdownMenu, ElForm, ElFormItem, ElIcon, ElPagination, ElTable, ElTableColumn, ElTag } from 'element-plus';
import { computed, ref } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { api, ApiError } from '../api/client';
import type { DependencyRow, LibraryRow, PageRow, TopLink, VersionRow } from '../api/types';
import EcosystemSelect from '../components/common/EcosystemSelect.vue';
import EmptyState from '../components/common/EmptyState.vue';
import ErrorState from '../components/common/ErrorState.vue';
import LoadingPanel from '../components/common/LoadingPanel.vue';
import KeyValue, { type KeyValueEntry } from '../components/common/KeyValue.vue';
import PageHeader from '../components/common/PageHeader.vue';
import RowTable from '../components/common/RowTable.vue';
import { messages } from '../i18n';
import { notifyError } from '../stores/notify';
import { ecosystemOptions } from '../stores/catalog';
import { scopeStore, setLibrary } from '../stores/scope';
import { readNumber, readString, useQuerySync } from '../utils/query';
import { hasActiveTextSelection } from '../utils/selection';

const route = useRoute();
const router = useRouter();
const { sync } = useQuerySync();
const ecosystem = ref(readString(route.query.ecosystem));
// The backend library list ignores the ecosystem parameter, so the filter
// runs over the full list client-side: options stay stable while filtering,
// and changing the selection needs no refetch.
const allLibraries = ref<LibraryRow[]>([]);
const filteredLibraries = computed(() =>
  ecosystem.value ? allLibraries.value.filter((row) => row.ecosystem === ecosystem.value) : allLibraries.value,
);
// Same client-side paging shape as the review and approval queues: the
// catalog fetch is one full list, pagination only bounds the rendered rows.
const page = ref(Math.max(1, readNumber(route.query.page, 1)));
const size = ref(Math.min(50, Math.max(1, readNumber(route.query.size, 20))));
const pagedLibraries = computed(() => {
  const totalPages = Math.max(1, Math.ceil(filteredLibraries.value.length / size.value));
  if (page.value > totalPages) page.value = totalPages;
  const start = (page.value - 1) * size.value;
  return filteredLibraries.value.slice(start, start + size.value);
});
const catalogEcosystems = computed(() => ecosystemOptions(allLibraries.value));
const currentVersions = ref<VersionRow[]>([]);
const expandedKey = ref('');
const expandedLibrary = ref<LibraryRow | null>(null);
const loading = ref(false);
const error = ref('');
const requestId = ref('');
const stableOnly = ref(false);

const visibleVersions = computed(() =>
  stableOnly.value ? currentVersions.value.filter((row) => !row.prerelease) : currentVersions.value,
);

// Page picker: the reader is URL-addressed, so this is how a version turns into
// a readable page without guessing addresses.
const pagesOpen = ref(false);
const pagesLoading = ref(false);
const pagesError = ref('');
const pagesRequestId = ref('');
const pageRows = ref<PageRow[]>([]);
const pageTotal = ref(0);
const pageLimit = 50;
const pageOffset = ref(0);
const pageLibrary = ref<LibraryRow | null>(null);
const linkStatsOpen = ref(false);
const linkStatsLoading = ref(false);
const linkStatsError = ref('');
const linkStatsRequestId = ref('');
const linkStatsRows = ref<TopLink[]>([]);
const linkStatsSummary = ref<KeyValueEntry[]>([]);
const linkStatsLibrary = ref<LibraryRow | null>(null);
const linkStatsVersion = ref<VersionRow | null>(null);
const pageVersion = ref<VersionRow | null>(null);

// Dependency dialog: reads the repo_dependencies table, which only holds rows
// for versions already indexed. The clicked library and version rows provide
// every lookup key, so no name-based guessing is needed.
const depsOpen = ref(false);
const depsLoading = ref(false);
const depsError = ref('');
const depsRequestId = ref('');
const depsRows = ref<DependencyRow[]>([]);
const depEcosystem = ref('');
const depsLibrary = ref<LibraryRow | null>(null);
const depsVersion = ref<VersionRow | null>(null);

const LINK_COLUMNS = ['url', 'inlinks'] as const;

const depsTitle = computed(() => {
  const lib = depsLibrary.value?.name || '';
  const ver = depsVersion.value?.version || '';
  return messages.value.catalog.depsTitle(lib, ver);
});

const linkStatsTitle = computed(() => {
  const lib = linkStatsLibrary.value?.name || '';
  const ver = linkStatsVersion.value?.version || '';
  return messages.value.catalog.linkStatsTitle(lib, ver);
});

const pagesTitle = computed(() => {
  const lib = pageLibrary.value?.name || '';
  const ver = pageVersion.value?.version || '';
  return messages.value.catalog.pagesOf(lib, ver);
});

function syncCatalogQuery(): void {
  sync({
    ecosystem: ecosystem.value || undefined,
    page: page.value === 1 ? undefined : page.value,
    size: size.value === 20 ? undefined : size.value,
  });
}

function onPageChange(): void {
  collapseVersions();
  syncCatalogQuery();
}

function onEcosystemChange(): void {
  page.value = 1;
  collapseVersions();
  syncCatalogQuery();
}

function libraryKey(row: LibraryRow): string {
  return `${row.ecosystem ?? ''}\u0000${row.name}`;
}

function isExpanded(row: LibraryRow): boolean {
  return expandedKey.value === libraryKey(row);
}

function collapseVersions(): void {
  expandedKey.value = '';
  expandedLibrary.value = null;
  currentVersions.value = [];
}

const depEcosystems = computed(() => ecosystemOptions(depsRows.value));

async function reload(): Promise<void> {
  syncCatalogQuery();
  loading.value = true;
  error.value = '';
  try {
    const { data } = await api('/catalog', {});
    if (data.kind === 'libraries') allLibraries.value = data.items;
    collapseVersions();
  } catch (err) {
    error.value = err instanceof ApiError ? err.message : messages.value.common.loadFailed;
    requestId.value = err instanceof ApiError ? err.requestId : '';
  } finally {
    loading.value = false;
  }
}

async function toggleVersions(row: LibraryRow): Promise<void> {
  if (isExpanded(row)) {
    collapseVersions();
    return;
  }
  try {
    const { data } = await api('/catalog', {
      params: { library: row.name, ecosystem: row.ecosystem || undefined },
    });
    if (data.kind === 'versions') currentVersions.value = data.items;
    expandedKey.value = libraryKey(row);
    expandedLibrary.value = row;
  } catch (err) {
    notifyError(err, messages.value.catalog.loadVersionsFailed);
  }
}

function asLibrary(row: unknown): LibraryRow {
  return row as LibraryRow;
}

function openLibraryRow(row: unknown): void {
  void toggleVersions(asLibrary(row));
}

// Row activation stands down after a drag selection: the mouseup ending a
// copy is also a row click, and opening the row would destroy the selection.
function onLibraryRowClick(row: unknown): void {
  if (hasActiveTextSelection()) return;
  openLibraryRow(row);
}

function onPageRowClick(row: unknown): void {
  if (hasActiveTextSelection()) return;
  openPage(row);
}

function drill(row: LibraryRow, target: 'search' | 'answer'): void {
  setLibrary(row.name);
  scopeStore.ecosystem = row.ecosystem || '';
  void router.push(`/${target}`);
}

function asVersion(row: unknown): VersionRow {
  return row as VersionRow;
}

function openPages(version: VersionRow): void {
  const library = expandedLibrary.value;
  pageLibrary.value = library;
  pageVersion.value = version;
  pageOffset.value = 0;
  pageRows.value = [];
  pagesError.value = '';
  pagesRequestId.value = '';
  pagesOpen.value = true;
  void loadPages();
}

async function loadPages(): Promise<void> {
  const library = pageLibrary.value;
  const version = pageVersion.value;
  if (!library || !version) return;
  pagesLoading.value = true;
  pagesError.value = '';
  pagesRequestId.value = '';
  try {
    const { data } = await api('/pages', {
      params: {
        library: library.name,
        version: version.version,
        ecosystem: library.ecosystem || undefined,
        limit: pageLimit,
        offset: pageOffset.value,
      },
    });
    pageRows.value = data.items;
    pageTotal.value = data.total;
  } catch (err) {
    pagesError.value = err instanceof ApiError ? err.message : messages.value.catalog.pagesFailed;
    pagesRequestId.value = err instanceof ApiError ? err.requestId : '';
  } finally {
    pagesLoading.value = false;
  }
}

function pageBy(direction: number): void {
  pageOffset.value = Math.max(0, pageOffset.value + direction * pageLimit);
  void loadPages();
}

function resetPages(): void {
  pageRows.value = [];
  pageTotal.value = 0;
  pagesError.value = '';
  pagesRequestId.value = '';
}

function openLinkStats(version: VersionRow): void {
  linkStatsLibrary.value = expandedLibrary.value;
  linkStatsVersion.value = version;
  linkStatsRows.value = [];
  linkStatsSummary.value = [];
  linkStatsError.value = '';
  linkStatsRequestId.value = '';
  linkStatsOpen.value = true;
  void loadLinkStats();
}

async function loadLinkStats(): Promise<void> {
  const library = linkStatsLibrary.value;
  const version = linkStatsVersion.value;
  if (!library || !version) return;
  linkStatsLoading.value = true;
  linkStatsError.value = '';
  linkStatsRequestId.value = '';
  try {
    const { data } = await api('/link-stats', {
      params: {
        library: library.name,
        version: version.version,
        ecosystem: library.ecosystem || undefined,
        limit: 20,
      },
    });
    if (data.kind === 'version') {
      linkStatsRows.value = data.items;
      linkStatsSummary.value = Object.entries(data.summary).map(([label, value]) => ({
        label,
        value: typeof value === 'object' ? JSON.stringify(value) : String(value ?? ''),
      }));
    }
  } catch (err) {
    linkStatsError.value = err instanceof ApiError ? err.message : messages.value.catalog.linkStatsFailed;
    linkStatsRequestId.value = err instanceof ApiError ? err.requestId : '';
  } finally {
    linkStatsLoading.value = false;
  }
}

function resetLinkStats(): void {
  linkStatsRows.value = [];
  linkStatsSummary.value = [];
  linkStatsError.value = '';
  linkStatsLibrary.value = null;
  linkStatsVersion.value = null;
}

function openDeps(version: VersionRow): void {
  const library = expandedLibrary.value;
  depsLibrary.value = library;
  depsVersion.value = version;
  depsRows.value = [];
  depsError.value = '';
  depsRequestId.value = '';
  depsOpen.value = true;
  void loadDeps();
}

async function loadDeps(): Promise<void> {
  const library = depsLibrary.value;
  const version = depsVersion.value;
  if (!library || !version) return;
  depsLoading.value = true;
  depsError.value = '';
  depsRequestId.value = '';
  try {
    const { data } = await api('/repo-deps', {
      params: {
        library: library.name,
        version: version.version,
        ecosystem: library.ecosystem || undefined,
        dep_ecosystem: depEcosystem.value || undefined,
      },
    });
    depsRows.value = data.items;
  } catch (err) {
    depsError.value = err instanceof ApiError ? err.message : messages.value.catalog.depsFailed;
    depsRequestId.value = err instanceof ApiError ? err.requestId : '';
  } finally {
    depsLoading.value = false;
  }
}

function resetDeps(): void {
  depsRows.value = [];
  depEcosystem.value = '';
  depsError.value = '';
  depsRequestId.value = '';
  depsVersion.value = null;
  depsLibrary.value = null;
}

function openPage(row: unknown): void {
  const page = row as PageRow;
  const library = pageLibrary.value;
  const version = pageVersion.value;
  if (!page.url) return;
  void router.push({
    path: '/reader',
    query: {
      url: page.url,
      mode: 'page',
      library: library?.name || undefined,
      version: version?.version || undefined,
      ecosystem: library?.ecosystem || undefined,
    },
  });
}

function drillInsight(row: LibraryRow, path: string): void {
  setLibrary(row.name);
  scopeStore.ecosystem = row.ecosystem || '';
  void router.push({ path, query: { library: row.name, ecosystem: row.ecosystem || undefined } });
}

void reload();
</script>

<style scoped>
.libref-prerelease-tag {
  margin-left: var(--sp-1-5);
}
.libref-expand-icon {
  transition: transform var(--duration-fast) var(--ease-base);
}
.libref-expand-icon--open {
  transform: rotate(180deg);
}
</style>
