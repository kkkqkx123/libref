<template>
  <!-- Field group only: the host page owns the single form and decides
       where these items land in its layout, so they align with the
       surrounding fields instead of forming a second inline system. -->
    <el-form-item :label="messages.common.library">
      <LibrefSelect
        v-model="scopeStore.library"
        filterable
        clearable
        :placeholder="messages.common.allLibraries"
        @change="onLibraryChange">
        <el-option
          v-for="library in libraries"
          :key="`${library.ecosystem}/${library.name}`"
          :label="`${library.name}（${library.ecosystem}）`"
          :value="library.name"
        />
      </LibrefSelect>
    </el-form-item>
    <el-form-item :label="messages.common.version">
      <LibrefSelect
        v-model="scopeStore.version"
        filterable
        clearable
        :placeholder="messages.common.allVersions">
        <el-option
          v-for="version in versions"
          :key="version.version"
          :label="version.version"
          :value="version.version"
        />
      </LibrefSelect>
    </el-form-item>
    <el-form-item :label="messages.common.ecosystem">
      <EcosystemSelect v-model="scopeStore.ecosystem" :options="ecosystems" :placeholder="messages.common.allEcosystems" />
    </el-form-item>
    <el-form-item v-if="showProfile" :label="messages.common.profile">
      <el-input v-model="scopeStore.profile" clearable placeholder="usage" />
    </el-form-item>
    <el-form-item v-if="showPreset" :label="messages.common.preset" class="libref-span-all">
      <el-radio-group v-model="scopeStore.preset">
        <el-radio-button value="precise">{{ messages.common.precise }}</el-radio-button>
        <el-radio-button value="balanced">{{ messages.common.balanced }}</el-radio-button>
        <el-radio-button value="thorough">{{ messages.common.thorough }}</el-radio-button>
      </el-radio-group>
    </el-form-item>
    <el-form-item v-if="showLimit" :label="messages.common.limit">
      <el-input-number
        v-model="scopeStore.resultLimit"
        :min="RESULT_LIMIT_MIN"
        :max="RESULT_LIMIT_MAX" class="libref-w-full"/>
    </el-form-item>
</template>

<script setup lang="ts">
import { ElFormItem, ElInput, ElInputNumber, ElOption, ElRadioButton, ElRadioGroup } from 'element-plus';
import { computed, onMounted, watch } from 'vue';
import EcosystemSelect from '../common/EcosystemSelect.vue';
import LibrefSelect from '../common/LibrefSelect.vue';
import { api } from '../../api/client';
import type { VersionRow } from '../../api/types';
import { catalogStore, ecosystemOptions } from '../../stores/catalog';
import { notifyError } from '../../stores/notify';
import { RESULT_LIMIT_MAX, RESULT_LIMIT_MIN, scopeStore, setLibrary } from '../../stores/scope';
import { messages } from '../../i18n';

withDefaults(
  defineProps<{ showPreset?: boolean; showLimit?: boolean; showProfile?: boolean }>(),
  { showPreset: false, showLimit: false, showProfile: false },
);

const libraries = computed(() => catalogStore.libraries);
const ecosystems = computed(() => ecosystemOptions(catalogStore.libraries));
const versions = computed<VersionRow[]>(() => catalogStore.versionsByLibrary[scopeStore.library] || []);

async function ensureLibraries(): Promise<void> {
  if (catalogStore.loaded) return;
  try {
    const { data } = await api('/catalog', {});
    if (data.kind === 'libraries') catalogStore.libraries = data.items;
    catalogStore.loaded = true;
  } catch (error) {
    notifyError(error, messages.value.errors.loadCatalogFailed);
  }
}

async function ensureVersions(): Promise<void> {
  if (!scopeStore.library) return;
  if (catalogStore.versionsByLibrary[scopeStore.library]) return;
  try {
    const { data } = await api('/catalog', {
      params: { library: scopeStore.library, ecosystem: scopeStore.ecosystem || undefined },
    });
    if (data.kind === 'versions') {
      catalogStore.versionsByLibrary[scopeStore.library] = data.items;
    }
  } catch (error) {
    notifyError(error, messages.value.errors.loadVersionsFailed);
  }
}

function onLibraryChange(): void {
  setLibrary(scopeStore.library);
  // The library option already carries its ecosystem; selecting a library
  // pins the ecosystem filter to it so the two controls cannot contradict
  // each other. Clearing the library leaves the ecosystem filter untouched.
  const match = catalogStore.libraries.find((row) => row.name === scopeStore.library);
  if (match?.ecosystem) scopeStore.ecosystem = match.ecosystem;
  void ensureVersions();
}

onMounted(() => {
  void ensureLibraries().then(() => ensureVersions());
});

watch(
  () => scopeStore.library,
  () => {
    void ensureVersions();
  },
);
</script>

