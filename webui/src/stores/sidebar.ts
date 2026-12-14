// Sidebar width helpers: clamping, snap-to-fit and persistence. The component
// owns the live width ref; this module keeps the numeric policy and the
// storage access in one testable place. Bounds mirror the sidebar tokens.
export const SIDEBAR_MIN_WIDTH = 140;
export const SIDEBAR_MAX_WIDTH = 320;
export const SIDEBAR_DEFAULT_WIDTH = 200;
export const SIDEBAR_SNAP_PX = 6;
export const SIDEBAR_KEYBOARD_STEP = 8;
export const SIDEBAR_STORAGE_KEY = 'libref.sidebar-width';

export function clampSidebarWidth(value: number): number {
  if (!Number.isFinite(value)) return SIDEBAR_DEFAULT_WIDTH;
  return Math.min(SIDEBAR_MAX_WIDTH, Math.max(SIDEBAR_MIN_WIDTH, value));
}

export function snapSidebarWidth(next: number, fit: number): number {
  if (Number.isFinite(fit) && Math.abs(next - fit) <= SIDEBAR_SNAP_PX) {
    return clampSidebarWidth(fit);
  }
  return clampSidebarWidth(next);
}

export function loadSidebarWidth(): number {
  try {
    const saved = localStorage.getItem(SIDEBAR_STORAGE_KEY);
    if (saved === null) return SIDEBAR_DEFAULT_WIDTH;
    return clampSidebarWidth(Number(saved));
  } catch {
    return SIDEBAR_DEFAULT_WIDTH;
  }
}

export function saveSidebarWidth(value: number): void {
  try {
    localStorage.setItem(SIDEBAR_STORAGE_KEY, String(Math.round(clampSidebarWidth(value))));
  } catch {
    // Persistence is best-effort; the live width still applies for the session.
  }
}
