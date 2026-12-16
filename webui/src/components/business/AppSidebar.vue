<template>
  <div class="libref-sidebar-wrap">
    <el-aside width="var(--sidebar-width)" class="libref-sidebar libref-surface-card">
      <el-menu ref="navRef" :default-active="active" router class="libref-sidebar-menu">
        <template v-for="group in visibleGroups" :key="group.name">
          <div class="libref-sidebar-title" aria-hidden="true">{{ group.name }}</div>
          <el-menu-item v-for="item in group.items" :key="item.path" :index="item.path">
            <span class="libref-sidebar-label" :title="item.title">{{ item.title }}</span>
          </el-menu-item>
        </template>
      </el-menu>
    </el-aside>
    <div
      class="libref-sidebar-resize"
      :class="{ 'libref-sidebar-active': resizing }"
      role="separator"
      aria-orientation="vertical"
      :aria-label="resizeTitle"
      :aria-valuenow="roundedWidth"
      :aria-valuemin="minWidth"
      :aria-valuemax="maxWidth"
      tabindex="0"
      :title="resizeTitle"
      @pointerdown="startResize"
      @dblclick="fitWidth"
      @keydown="onResizeKey"
    />
  </div>
</template>

<script setup lang="ts">
import { ElAside, ElMenu, ElMenuItem } from 'element-plus';
import { computed, onMounted, onUnmounted, ref } from 'vue';
import { useRoute } from 'vue-router';
import { messages } from '../../i18n';
import { NAV_ROUTES, type NavGroupKey } from '../../router/nav';
import { hasScope, hasScopes } from '../../stores/auth';
import {
  SIDEBAR_KEYBOARD_STEP,
  SIDEBAR_MAX_WIDTH,
  SIDEBAR_MIN_WIDTH,
  SIDEBAR_STORAGE_KEY,
  clampSidebarWidth,
  loadSidebarWidth,
  saveSidebarWidth,
  snapSidebarWidth,
} from '../../stores/sidebar';

// Group order and presentation only; membership and permissions come from the
// shared route table so the sidebar cannot disagree with the router guard.
const GROUPS: { group: NavGroupKey }[] = [
  { group: 'retrieval' },
  { group: 'insights' },
  { group: 'ingestTasks' },
  { group: 'governance' },
];

const route = useRoute();
const active = computed(() => route.path);

const visibleGroups = computed(() => {
  const m = messages.value;
  return GROUPS.map((entry) => ({
    name: m.nav[entry.group],
    items: NAV_ROUTES
      .filter((item) => item.group === entry.group)
      .filter((item) =>
        item.any ? item.scopes.some((scope) => hasScope(scope)) : hasScopes(item.scopes),
      )
      .map((item) => ({ path: item.route.path, title: m.nav[item.titleKey] })),
  })).filter((group) => group.items.length > 0);
});

const width = ref(loadSidebarWidth());
const resizing = ref(false);
const navRef = ref<{ $el?: unknown } | null>(null);
const roundedWidth = computed(() => Math.round(width.value));
const minWidth = SIDEBAR_MIN_WIDTH;
const maxWidth = SIDEBAR_MAX_WIDTH;
const resizeTitle = computed(
  () => `${messages.value.sidebar.resizeHint} (${messages.value.sidebar.fitHint})`,
);
let touched = false;
let moveHandler: ((event: PointerEvent) => void) | null = null;
let upHandler: (() => void) | null = null;

function applyWidth(next: number): void {
  width.value = clampSidebarWidth(next);
  document.documentElement.style.setProperty('--sidebar-width', `${Math.round(width.value)}px`);
}

function menuElement(): HTMLElement | null {
  const host = navRef.value?.$el;
  return host instanceof HTMLElement ? host : null;
}

// Edge-fitted width: the widest row content plus the menu inset. Labels stay
// in the DOM and only ellipsis when clipped, so scrollWidth is the true width.
function measureFitWidth(): number {
  const menu = menuElement();
  if (!menu) return width.value;
  let widest = 0;
  menu.querySelectorAll('.el-menu-item').forEach((row) => {
    widest = Math.max(widest, (row as HTMLElement).scrollWidth);
  });
  const cs = getComputedStyle(menu);
  const inset = Number.parseFloat(cs.paddingLeft) + Number.parseFloat(cs.paddingRight);
  return clampSidebarWidth(Math.ceil(widest + (Number.isFinite(inset) ? inset : 0)) + 1);
}

function fitWidth(): void {
  touched = true;
  applyWidth(measureFitWidth());
  saveSidebarWidth(width.value);
}

function stopResize(): void {
  if (moveHandler) window.removeEventListener('pointermove', moveHandler);
  if (upHandler) {
    window.removeEventListener('pointerup', upHandler);
    window.removeEventListener('pointercancel', upHandler);
  }
  moveHandler = null;
  upHandler = null;
  resizing.value = false;
  document.body.style.cursor = '';
  document.body.style.userSelect = '';
}

function startResize(event: PointerEvent): void {
  event.preventDefault();
  touched = true;
  const startX = event.clientX;
  const startWidth = width.value;
  const fit = measureFitWidth();
  resizing.value = true;
  document.body.style.cursor = 'col-resize';
  document.body.style.userSelect = 'none';

  const onMove = (moveEvent: PointerEvent): void => {
    applyWidth(snapSidebarWidth(startWidth + (moveEvent.clientX - startX), fit));
  };
  const onUp = (): void => {
    stopResize();
    saveSidebarWidth(width.value);
  };
  moveHandler = onMove;
  upHandler = onUp;
  window.addEventListener('pointermove', onMove);
  window.addEventListener('pointerup', onUp);
  window.addEventListener('pointercancel', onUp);
}

function onResizeKey(event: KeyboardEvent): void {
  let next: number | null = null;
  if (event.key === 'ArrowLeft') next = width.value - SIDEBAR_KEYBOARD_STEP;
  else if (event.key === 'ArrowRight') next = width.value + SIDEBAR_KEYBOARD_STEP;
  else if (event.key === 'Home') next = SIDEBAR_MIN_WIDTH;
  else if (event.key === 'End') next = SIDEBAR_MAX_WIDTH;
  else return;
  event.preventDefault();
  touched = true;
  applyWidth(next);
  saveSidebarWidth(width.value);
}

onMounted(() => {
  applyWidth(width.value);
  // Without a saved width the first paint fits the current locale instead of
  // trusting the fallback default. Waiting for fonts keeps labels unclipped.
  let saved: string | null = null;
  try {
    saved = localStorage.getItem(SIDEBAR_STORAGE_KEY);
  } catch {
    return;
  }
  if (saved !== null) return;
  const fonts = (document as Document & { fonts?: { ready: Promise<unknown> } }).fonts;
  if (!fonts) return;
  void fonts.ready.then(
    () => {
      if (!touched) applyWidth(measureFitWidth());
    },
    () => {},
  );
});

onUnmounted(() => {
  stopResize();
});
</script>

<style scoped>
.libref-sidebar-wrap {
  position: relative;
  display: flex;
  flex: none;
  min-height: 0;
}
.libref-sidebar {
  flex: none;
  height: 100%;
  overflow-y: auto;
  overflow-x: hidden;
  border-right: 1px solid var(--border-default);
}
.libref-sidebar-menu {
  --el-menu-bg-color: var(--surface-card);
  --el-menu-hover-bg-color: var(--surface-hover);
  --el-menu-active-color: var(--brand);
  --el-menu-text-color: var(--text-secondary);
  --el-menu-border-color: var(--surface-card);
  --el-menu-item-height: var(--sidebar-item-height);
  --el-menu-item-font-size: var(--fs-sm);
  padding: var(--sp-2);
  border-right: 0;
}
.libref-sidebar-title {
  margin: 0;
  padding: var(--sp-4) var(--sp-2) var(--sp-1);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--text-placeholder);
  font-size: var(--fs-xs);
  font-weight: var(--fw-medium);
  line-height: var(--lh-tight);
}
.libref-sidebar-menu .el-menu-item {
  height: var(--sidebar-item-height);
  margin: 0;
  border-radius: var(--radius-small);
  color: var(--text-secondary);
  font-size: var(--fs-sm);
  font-weight: var(--fw-regular);
  line-height: var(--lh-tight);
}
.libref-sidebar-menu .el-menu-item + .el-menu-item {
  margin-top: var(--sp-1);
}
/* Element Plus marks the active entry with its own state class; the attribute
   selector keeps the linted custom-class namespace intact. */
.libref-sidebar-menu .el-menu-item[class*="is-active"] {
  background-color: var(--brand-light);
  color: var(--brand);
  font-weight: var(--fw-medium);
}
.libref-sidebar-label {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.libref-sidebar-resize {
  position: absolute;
  top: 0;
  right: calc(var(--sp-1-5) * -1);
  z-index: var(--z-sidebar);
  display: flex;
  justify-content: center;
  width: var(--sidebar-resize-width);
  height: 100%;
  background: transparent;
  cursor: col-resize;
  touch-action: none;
  transition: background-color var(--duration-fast) var(--ease-base);
}
.libref-sidebar-resize:hover {
  background: var(--brand-light);
}
.libref-sidebar-resize.libref-sidebar-active {
  background: var(--brand);
}
</style>
