<template>
  <el-config-provider :locale="elementLocale">
    <el-container class="libref-root">
      <AppHeader />
      <el-alert
        v-if="healthStore.degraded"
        type="warning"
        show-icon
        :closable="false"
        class="libref-health-banner"
        :title="messages.health.degradedTitle"
        :description="messages.health.degradedHint(healthStore.failing.join('; '))"
      />
      <el-container class="libref-shell">
        <AppSidebar v-if="showSidebar" />
        <el-main class="libref-main">
          <router-view />
        </el-main>
      </el-container>
    </el-container>
  </el-config-provider>
</template>

<script setup lang="ts">
import { ElAlert, ElConfigProvider, ElContainer, ElMain } from 'element-plus';
import { computed, onMounted, onUnmounted } from 'vue';
import { useRoute } from 'vue-router';
import { elementLocale } from './i18n/element';
import { messages } from './i18n';
import { healthStore, startHealthPolling, stopHealthPolling } from './stores/health';
import AppHeader from './components/business/AppHeader.vue';
import AppSidebar from './components/business/AppSidebar.vue';

const route = useRoute();
const showSidebar = computed(() => route.path !== '/login');

onMounted(() => {
  startHealthPolling();
});

onUnmounted(() => {
  stopHealthPolling();
});
</script>

<style>
html,
body,
#app {
  margin: 0;
  height: 100%;
}
body {
  background: var(--surface-bg);
  color: var(--text-primary);
  font-family: var(--font-sans);
  font-size: var(--fs-base);
  font-weight: var(--fw-regular);
  line-height: var(--lh-body);
}
</style>

<style scoped>
.libref-root {
  height: var(--layout-shell-height);
  flex-direction: column;
}
.libref-shell {
  flex: 1;
  min-height: 0;
}
.libref-main {
  padding: 0;
  overflow-y: auto;
  min-width: 0;
}
.libref-health-banner {
  border-radius: var(--radius-none);
}
</style>
