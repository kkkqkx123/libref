<template>
  <div class="libref-page">
    <PageHeader :title="messages.routes.ingest" :description="messages.ingest.description" />
    <QuotaNotice v-if="quotaReset !== null" :reset-at="quotaReset">
      <el-button size="small" type="primary" :loading="busy" @click="retryQuota">
        {{ messages.common.retry }}
      </el-button>
    </QuotaNotice>
    <el-steps :active="step" finish-status="success" class="libref-steps">
      <el-step :title="messages.ingest.stepResolve" />
      <el-step :title="messages.ingest.stepProbe" />
      <el-step :title="messages.ingest.stepSubmit" />
    </el-steps>

    <div v-if="step === 0" class="libref-card">
      <h4>{{ messages.ingest.step1 }}</h4>
      <el-form @submit.prevent="resolve">
        <el-form-item :label="messages.common.ecosystem">
          <el-input v-model="form.ecosystem" :placeholder="messages.ingest.ecosystemPlaceholder" class="libref-w-200"/>
        </el-form-item>
        <el-form-item :label="messages.common.name">
          <el-input v-model="form.name" :placeholder="messages.ingest.namePlaceholder" class="libref-w-280"/>
        </el-form-item>
        <el-form-item :label="messages.common.version">
          <el-input v-model="form.version" :placeholder="messages.ingest.versionPlaceholder" class="libref-w-200"/>
        </el-form-item>
        <el-form-item :label="messages.ingest.target">
          <el-radio-group v-model="resolveTarget">
            <el-radio-button value="docs">{{ messages.common.docs }}</el-radio-button>
            <el-radio-button value="repo">{{ messages.common.repo }}</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item>
          <el-checkbox v-model="scopeStore.includePrerelease">{{ messages.common.includePrerelease }}</el-checkbox>
        </el-form-item>
        <el-form-item>
          <el-button type="primary" :loading="busy" :disabled="!form.name.trim()" @click="resolve">
            {{ messages.common.parse }}
          </el-button>
        </el-form-item>
      </el-form>
      <div v-if="resolution" class="libref-resolution">
        <KeyValue :entries="resolutionEntries" />
        <div v-if="repoRedirect" class="libref-repo-redirect">
          <p class="libref-muted">{{ messages.ingest.repoRedirectHint }}</p>
          <el-button type="primary" @click="goRequests">{{ messages.ingest.goRequests }}</el-button>
        </div>
        <el-button v-else type="primary" @click="step = 1">{{ messages.ingest.stepToProbe }}</el-button>
      </div>
    </div>

    <div v-if="step === 0" class="libref-card">
      <h4>{{ messages.ingest.discoveryTitle }}</h4>
      <div class="libref-discovery-actions">
        <el-button size="small" :loading="busy" @click="discover('registry')">
          {{ messages.ingest.discoverRegistry }}
        </el-button>
        <el-button size="small" :loading="busy" @click="discover('web')">
          {{ messages.ingest.discoverWeb }}
        </el-button>
        <el-button size="small" :loading="busy" @click="discover('github')">
          {{ messages.ingest.discoverGithub }}
        </el-button>
      </div>
      <p v-if="discoverySource" class="libref-muted">{{ discoverySource }}</p>
      <EmptyState v-if="discovered && discovery.length === 0" :description="messages.ingest.discoveryEmpty" />
      <el-table v-else-if="discovery.length > 0" :data="discovery" size="small" stripe class="libref-w-full">
        <el-table-column prop="name" :label="messages.common.name" />
        <el-table-column prop="title" :label="messages.catalog.descriptionCol" show-overflow-tooltip />
        <el-table-column prop="url" label="URL" show-overflow-tooltip />
        <el-table-column prop="version" :label="messages.common.version" width="140" />
        <el-table-column :label="messages.common.actions" width="90">
          <template #default="scope">
            <el-button link type="primary" size="small" @click="applyDiscovery(scope.row)">
              {{ messages.ingest.applyRow }}
            </el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <div v-if="step === 1" class="libref-card">
      <h4>{{ messages.ingest.step2 }}</h4>
      <p class="libref-muted">{{ messages.ingest.probeAddress(probeAddress) }}</p>
      <el-form @submit.prevent="probe">
        <el-form-item :label="messages.ingest.probeDocSamples">
          <el-input-number v-model="docSampleLimit" :min="1" :max="100" />
        </el-form-item>
        <el-form-item :label="messages.ingest.probeDocPages">
          <el-input-number v-model="docMaxPages" :min="1" />
        </el-form-item>
        <el-form-item :label="messages.ingest.probeFetchSamples">
          <el-input-number v-model="docFetchSampleLimit" :min="0" :max="100" />
        </el-form-item>
        <el-form-item :label="messages.ingest.probeScope">
          <el-input v-model="docScope" type="textarea" :rows="3" :placeholder="messages.ingest.probeScopePlaceholder" class="libref-w-420" />
        </el-form-item>
        <el-form-item :label="messages.ingest.probePrefilter">
          <el-checkbox v-model="docPrefilter">{{ messages.ingest.probePrefilterHint }}</el-checkbox>
        </el-form-item>
        <el-form-item>
          <el-button type="primary" :loading="busy" @click="probe">{{ messages.ingest.startProbe }}</el-button>
          <el-button @click="step = 0">{{ messages.common.previousStep }}</el-button>
        </el-form-item>
      </el-form>
      <div v-if="probeResult" class="libref-resolution">
        <RowTable :rows="[probeResult]" :columns="PROBE_COLUMNS" />
        <el-button type="primary" @click="step = 2">{{ messages.ingest.stepToSubmit }}</el-button>
      </div>
    </div>

    <div v-if="step === 2" class="libref-card">
      <h4>{{ messages.ingest.step3 }}</h4>
      <el-form @submit.prevent="submit">
        <el-form-item :label="messages.ingest.libraryName">
          <el-input v-model="form.name" class="libref-w-280"/>
        </el-form-item>
        <el-form-item :label="messages.common.version">
          <el-input v-model="submitVersion" :placeholder="messages.ingest.submitVersionPlaceholder" class="libref-w-200"/>
        </el-form-item>
        <el-form-item :label="messages.ingest.startUrl">
          <el-input v-model="submitUrl" class="libref-w-420"/>
        </el-form-item>
        <el-form-item :label="messages.ingest.maxPages">
          <el-input-number v-model="maxPages" :min="1" />
        </el-form-item>
        <el-form-item>
          <el-button @click="step = 1">{{ messages.common.previousStep }}</el-button>
          <el-button type="primary" :loading="busy" @click="submit">{{ messages.ingest.submitScrape }}</el-button>
        </el-form-item>
      </el-form>
    </div>

    <ErrorState v-if="error" :message="error" :request-id="requestId" @retry="resolve" />
  </div>
</template>

<script setup lang="ts">
import { ElButton, ElCheckbox, ElForm, ElFormItem, ElInput, ElInputNumber, ElRadioButton, ElRadioGroup, ElStep, ElSteps, ElTable, ElTableColumn } from 'element-plus';
import { computed, reactive, ref } from 'vue';
import { useRouter } from 'vue-router';
import { api, ApiError } from '../api/client';
import type { ColumnKey, DiscoveryCandidate, DocProbeResponse, JsonValue, ResolutionResponse } from '../api/types';
import EmptyState from '../components/common/EmptyState.vue';
import ErrorState from '../components/common/ErrorState.vue';
import KeyValue, { type KeyValueEntry } from '../components/common/KeyValue.vue';
import PageHeader from '../components/common/PageHeader.vue';
import QuotaNotice from '../components/common/QuotaNotice.vue';
import { messages } from '../i18n';
import RowTable from '../components/common/RowTable.vue';
import { notifySuccess } from '../stores/notify';
import { invalidateCatalog } from '../stores/catalog';
import { scopeStore } from '../stores/scope';

type DiscoverySource = 'registry' | 'web' | 'github';

const router = useRouter();
// Probe summary: the wizard shows the counts that decide whether to continue.
const PROBE_COLUMNS: readonly ColumnKey<DocProbeResponse>[] = [
  'source',
  'total_discovered',
  'accepted',
  'rejected',
  'truncated',
  'failed',
  'max_pages',
  'language_distribution',
  'usage_marked_pages',
  'code_budget_hint',
];

const step = ref(0);
const busy = ref(false);
const error = ref('');
const requestId = ref('');

const form = reactive({ ecosystem: '', name: '', version: '' });
const resolution = ref<ResolutionResponse | null>(null);
const probeResult = ref<DocProbeResponse | null>(null);
const repoRedirect = ref(false);
const resolveTarget = ref<'docs' | 'repo'>('docs');
const submitVersion = ref('');
const submitUrl = ref('');
const maxPages = ref<number | undefined>(undefined);
const docSampleLimit = ref<number | undefined>(undefined);
const docMaxPages = ref<number | undefined>(undefined);
const docPrefilter = ref(false);
const docFetchSampleLimit = ref<number | undefined>(undefined);
const docScope = ref('');
const discovery = ref<DiscoveryCandidate[]>([]);
const discoverySource = ref('');
const discovered = ref(false);

const resolutionEntries = computed<KeyValueEntry[]>(() => {
  if (!resolution.value) return [];
  return Object.entries(resolution.value)
    .filter(([, value]) => typeof value !== 'object')
    .map(([label, value]) => ({ label, value: String(value ?? '') }));
});

const probeAddress = computed(() => {
  if (!resolution.value) return '';
  const value = resolveTarget.value === 'repo'
    ? resolution.value.repo_url
    : resolution.value.docs_url ?? resolution.value.repo_url;
  return typeof value === 'string' ? value : '';
});

function parseScope(): Record<string, JsonValue> | null | undefined {
  const text = docScope.value.trim();
  if (!text) return null;
  try {
    const value = JSON.parse(text) as unknown;
    if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error();
    return value as Record<string, JsonValue>;
  } catch {
    fail(new Error(messages.value.ingest.invalidScope), messages.value.common.paramError);
    return undefined;
  }
}

// 429 is a quota refusal, not a failure: the submit path shows the reset time and
// a manual retry instead of an error panel.
const quotaReset = ref<string | null>(null);

function fail(err: unknown, title: string): void {
  if (err instanceof ApiError && err.status === 429) {
    quotaReset.value = err.resetAt || '';
    error.value = '';
    requestId.value = '';
    return;
  }
  error.value = err instanceof ApiError ? err.message : title;
  requestId.value = err instanceof ApiError ? err.requestId : '';
}

function retryQuota(): void {
  quotaReset.value = null;
  void submit();
}

async function discover(source: DiscoverySource): Promise<void> {
  const query = form.name.trim();
  if (!query) return;
  busy.value = true;
  error.value = '';
  discovered.value = false;
  try {
    const { data } =
      source === 'registry'
        ? await api('/library-search', {
            params: {
              query,
              ecosystem: form.ecosystem || undefined,
              limit: 10,
              include_prerelease: scopeStore.includePrerelease,
            },
          })
        : source === 'web'
          ? await api('/web-search', { params: { query, limit: 10 } })
          : await api('/github-search', { params: { query, limit: 10 } });
    discovery.value = data.items;
    discoverySource.value =
      source === 'registry'
        ? messages.value.ingest.discoverRegistry
        : source === 'web'
          ? messages.value.ingest.discoverWeb
          : messages.value.ingest.discoverGithub;
    discovered.value = true;
  } catch (err) {
    fail(err, messages.value.ingest.discoverFailed);
  } finally {
    busy.value = false;
  }
}

function applyDiscovery(row: unknown): void {
  const candidate = row as DiscoveryCandidate;
  if (candidate.name) form.name = candidate.name;
  if (candidate.version) form.version = candidate.version;
  const url =
    candidate.repo_url || candidate.docs_url || candidate.homepage || candidate.candidates[0];
  if (url) submitUrl.value = url;
}

async function resolve(): Promise<void> {
  busy.value = true;
  error.value = '';
  resolution.value = null;
  repoRedirect.value = false;
  try {
    const { data } = await api('/resolve', {
      params: {
        ecosystem: form.ecosystem || undefined,
        name: form.name.trim(),
        version: form.version || undefined,
        target: resolveTarget.value,
        include_prerelease: scopeStore.includePrerelease,
      },
    });
    resolution.value = data;
    if (resolveTarget.value === 'repo') {
      repoRedirect.value = true;
      return;
    }
    if (data.docs_url) {
      if (!submitUrl.value) submitUrl.value = data.docs_url;
      return;
    }
    repoRedirect.value = Boolean(data.repo_url);
  } catch (err) {
    fail(err, messages.value.ingest.resolveFailed);
  } finally {
    busy.value = false;
  }
}

function goRequests(): void {
  void router.push({
    path: '/requests',
    query: {
      kind: 'repo',
      library: form.name.trim(),
      source: probeAddress.value || submitUrl.value || undefined,
      version: submitVersion.value || form.version || undefined,
      ecosystem: form.ecosystem || undefined,
    },
  });
}

async function probe(): Promise<void> {
  const scope = parseScope();
  if (scope === undefined) return;
  busy.value = true;
  error.value = '';
  probeResult.value = null;
  try {
    const { data } = await api('/doc-probe', {
      method: 'POST',
      body: {
        start_url: probeAddress.value || submitUrl.value,
        scope,
        sample_limit: docSampleLimit.value,
        fetch_sample_limit: docFetchSampleLimit.value,
        max_pages: docMaxPages.value,
        prefilter: docPrefilter.value,
      },
    });
    probeResult.value = data;
    if (!submitUrl.value && probeAddress.value) submitUrl.value = probeAddress.value;
  } catch (err) {
    fail(err, messages.value.ingest.probeFailed);
  } finally {
    busy.value = false;
  }
}

async function submit(): Promise<void> {
  if (!form.name.trim() || !submitVersion.value.trim() || !submitUrl.value.trim()) return;
  busy.value = true;
  error.value = '';
  try {
    const { data } = await api('/scrape', {
      method: 'POST',
      body: {
        library: form.name.trim(),
        version: submitVersion.value.trim(),
        start_url: submitUrl.value.trim(),
        ecosystem: form.ecosystem || 'custom',
        max_pages: maxPages.value,
      },
    });
    invalidateCatalog();
    notifySuccess(messages.value.jobs.submitted(data.id));
    await router.push({ path: '/jobs', query: { id: String(data.id) } });
  } catch (err) {
    fail(err, messages.value.ingest.submitFailed);
  } finally {
    busy.value = false;
  }
}
</script>

<style scoped>
.libref-steps {
  margin-bottom: var(--sp-4);
}
.libref-resolution {
  margin-top: var(--sp-4);
  display: flex;
  flex-direction: column;
  gap: var(--sp-3);
  align-items: flex-start;
}
.libref-discovery-actions {
  display: flex;
  gap: var(--sp-2);
  margin-bottom: var(--sp-2);
}
</style>
