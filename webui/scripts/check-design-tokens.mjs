#!/usr/bin/env node
// Locks the design token catalogue: required variables must exist in both
// themes, and pages/components must reference tokens instead of raw values.
import { readFileSync, readdirSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = join(fileURLToPath(new URL('..', import.meta.url)), 'src');
const css = readFileSync(join(root, 'styles', 'tokens.css'), 'utf8');

const REQUIRED = [
  '--brand',
  '--brand-hover',
  '--brand-light',
  '--semantic-info',
  '--semantic-info-light',
  '--semantic-success',
  '--semantic-success-light',
  '--semantic-warning',
  '--semantic-warning-light',
  '--semantic-error',
  '--semantic-error-light',
  '--confidence-extracted',
  '--confidence-inferred',
  '--confidence-ambiguous',
  '--surface-bg',
  '--surface-card',
  '--surface-hover',
  '--surface-code',
  '--surface-overlay',
  '--text-primary',
  '--text-secondary',
  '--text-placeholder',
  '--text-disabled',
  '--border-default',
  '--border-light',
  '--shadow-card',
];

// Type, layout and motion tokens are invariants; they need not differ between
// themes, but must be declared once in :root.
const REQUIRED_LIGHT_ONLY = [
  '--fs-xs', '--fs-sm', '--fs-base', '--fs-lg', '--fs-xl',
  '--sp-1', '--sp-1-5', '--sp-2', '--sp-3', '--sp-4', '--sp-4-5', '--sp-5', '--sp-6', '--sp-8', '--sp-10',
  '--radius-small', '--radius-base', '--radius-circle', '--radius-none',
  '--lh-tight', '--lh-body', '--lh-relaxed',
  '--fw-regular', '--fw-medium', '--fw-semibold', '--fw-bold',
  '--font-sans', '--font-mono',
  '--layout-max', '--layout-shell-height', '--content-narrow', '--sidebar-width',
  '--sidebar-min-width', '--sidebar-max-width', '--sidebar-item-height', '--sidebar-resize-width',
  '--login-width', '--input-min',
  '--breakpoint-narrow',
  '--dialog-sm', '--dialog-md', '--dialog-lg', '--dialog-xl',
  '--form-label-sm', '--form-label-md', '--form-label-lg', '--form-label-xl',
  '--w-100', '--w-110', '--w-120', '--w-140', '--w-160', '--w-180',
  '--w-200', '--w-220', '--w-260', '--w-280', '--w-320', '--w-420',
  '--max-h-sm', '--max-h-lg',
  '--opacity-disabled',
  '--size-dot',
  '--z-header', '--z-sidebar', '--z-dialog', '--z-toast',
  '--duration-fast', '--ease-base',
];

function block(pattern) {
  const match = css.match(pattern);
  if (!match) throw new Error(`missing CSS block for ${pattern}`);
  return match[1];
}

function declared(text) {
  const out = new Set();
  for (const match of text.matchAll(/(--[\w-]+)\s*:/g)) out.add(match[1]);
  return out;
}

const light = declared(block(/:root\s*\{([\s\S]*?)\n\}/));
const dark = declared(block(/\.dark\s*\{([\s\S]*?)\n\}/));
for (const name of REQUIRED) {
  if (!light.has(name)) throw new Error(`token ${name} missing in :root`);
  if (!dark.has(name)) throw new Error(`token ${name} missing in .dark`);
}
for (const name of REQUIRED_LIGHT_ONLY) {
  if (!light.has(name)) throw new Error(`token ${name} missing in :root`);
}
// Element Plus mapping must stay in the token file.
if (!css.includes('--el-color-primary: var(--brand)')) {
  throw new Error('Element Plus primary mapping missing in tokens.css');
}
if (!css.includes('--el-text-color-placeholder: var(--text-placeholder)')) {
  throw new Error('Element Plus placeholder mapping missing in tokens.css');
}
if (!css.includes('--el-bg-color-overlay: var(--surface-card)')) {
  throw new Error('Element Plus overlay mapping missing in tokens.css');
}
if (!css.includes('--el-dialog-title-font-size: var(--fs-lg)')) {
  throw new Error('Element Plus dialog title mapping missing in tokens.css');
}
if (!css.includes('--el-dialog-content-font-size: var(--fs-base)')) {
  throw new Error('Element Plus dialog content mapping missing in tokens.css');
}
if (!css.includes('.el-drawer__title')) {
  throw new Error('Drawer title scale missing in tokens.css');
}
if (!css.includes('--el-dialog-padding-primary: var(--sp-4)')) {
  throw new Error('Element Plus dialog padding mapping missing in tokens.css');
}
// Form vertical rhythm is container-owned: the stacked-form gap rule and
// the inline item spacing must stay in the token file instead of drifting
// back to framework item margins.
if (!css.includes('.el-form:not(.el-form--inline)')) {
  throw new Error('stacked form rhythm missing in tokens.css');
}
if (!css.includes('.el-form--inline > .el-form-item')) {
  throw new Error('inline form item spacing missing in tokens.css');
}
if (!css.includes('.libref-stack-lg')) {
  throw new Error('section stack missing in tokens.css');
}

const RAW_COLOR = /(#[0-9a-fA-F]{3,8}\b|\b(?:rgba?|hsla?)\s*\([^)]*\))/g;
const COLOR_DECL = /\b(?:color|background-color|border-color|fill|stroke)\s*:\s*([^;]+);/g;
const NAMED_COLOR = /\b(?:black|white|red|green|blue|yellow|orange|purple|gray|grey|transparent)\b/i;
// Spacing, type and layout declarations must use tokens. Width/height and
// max/min variants are layout sizes backed by --layout-*, --dialog-*,
// --w-* and --max-h-*; 1px borders stay a convention, not a spacing token.
const SPACING_DECL = /\b(font-size|margin|margin-top|margin-bottom|margin-left|margin-right|padding|padding-top|padding-bottom|padding-left|padding-right|gap|row-gap|column-gap|border-radius|box-shadow|line-height|font-weight|letter-spacing|width|min-width|max-width|height|min-height|max-height)\s*:\s*([^;]+);/g;
const OPACITY_DECL = /\bopacity\s*:\s*([^;]+);/g;
const FONT_DECL = /\bfont-family\s*:\s*([^;]+);/g;
const Z_DECL = /\bz-index\s*:\s*([^;]+);/g;
const INLINE_STYLE = /\s(?:style|:style)\s*=/;
const TOKEN_REF = /var\(--((?:fs|sp|radius|shadow|lh|fw|font|layout|content|sidebar|login|input|dialog|form-label|w|max-h|opacity|size|z|breakpoint|duration|ease|transition|focus|surface|text|border|brand|semantic|confidence)-[\w-]+)\)/g;
const VAR_FALLBACK = /var\(--[\w-]+\s*,/;

function stripComments(text) {
  return text
    .replace(/\/\*[\s\S]*?\*\//g, '')
    .replace(/(^|[\s(])\/\/[^\n]*/gm, '$1')
    // @media preambles carry literal breakpoints by design (media conditions
    // cannot read custom properties); drop them so the width literal inside
    // a condition is not mistaken for a style declaration.
    .replace(/@media[^{]*\{/g, '{');
}

function checkStyleText(text, where) {
  const stripped = stripComments(text);
  const colors = stripped.match(RAW_COLOR);
  if (colors) throw new Error(`${where} uses raw color values: ${colors.join(', ')}`);
  if (INLINE_STYLE.test(stripped)) {
    throw new Error(`${where} uses inline style; use a token-backed utility class`);
  }
  for (const m of stripped.matchAll(COLOR_DECL)) {
    const value = m[1].trim();
    if (!/var\(--/.test(value) && NAMED_COLOR.test(value)) {
      throw new Error(`${where} uses a named color: ${value}`);
    }
  }
  if (VAR_FALLBACK.test(stripped)) {
    throw new Error(`${where} uses var() with a raw fallback; reference a plain token instead`);
  }
  for (const m of stripped.matchAll(SPACING_DECL)) {
    const prop = m[1];
    const value = m[2].trim();
    // A token-backed value contains var(--...); numeric px/rem without it is drift.
    // Unitless zeros, `auto` positioning, `100%` fluid widths and circular
    // `50%` dots stay exempt only when no px/rem literal is present.
    if (/\d+(?:px|rem)/.test(value) && !/var\(--/.test(value)) {
      throw new Error(`${where} hardcodes ${prop}: ${value}; use a spacing/layout token`);
    }
    if (prop === 'line-height' && !/var\(--lh-/.test(value)) {
      throw new Error(`${where} hardcodes line-height: ${value}; use a --lh-* token`);
    }
    if (prop === 'font-weight' && !/var\(--fw-/.test(value)) {
      throw new Error(`${where} hardcodes font-weight: ${value}; use a --fw-* token`);
    }
    if (prop === 'border-radius' && !/var\(--radius-/.test(value) && value !== '0' && value !== '50%') {
      throw new Error(`${where} hardcodes border-radius: ${value}; use a --radius-* token`);
    }
    if (prop === 'box-shadow' && !/var\(--shadow-/.test(value) && !/var\(--focus-/.test(value) && value !== 'none') {
      throw new Error(`${where} hardcodes box-shadow: ${value}; use a --shadow-* or --focus-* token`);
    }
    if ((prop === 'width' || prop === 'min-width' || prop === 'max-width' ||
      prop === 'height' || prop === 'min-height' || prop === 'max-height') &&
      /\d+(?:px|rem)/.test(value) && !/var\(--(?:layout|content|sidebar|login|input|dialog|form-label|w|max-h|size)-/.test(value)) {
      throw new Error(`${where} hardcodes ${prop}: ${value}; use a layout/size token`);
    }
    // Guard against a bad bulk rewrite that left the property name as its own
    // value (e.g. `margin: margin`), which is invalid CSS yet parses cleanly.
    if (/^[a-z-]+$/i.test(value) && value !== 'auto' && value !== 'normal' && value !== 'inherit') {
      throw new Error(`${where} has malformed ${m[1]}: ${value}`);
    }
  }
  for (const m of stripped.matchAll(OPACITY_DECL)) {
    const value = m[1].trim();
    if (!/var\(--opacity-/.test(value)) {
      throw new Error(`${where} hardcodes opacity: ${value}; use a --opacity-* token`);
    }
  }
  for (const m of stripped.matchAll(FONT_DECL)) {
    const value = m[1].trim();
    if (!/var\(--font-/.test(value)) {
      throw new Error(`${where} hardcodes font-family: ${value}; use a --font-* token`);
    }
  }
  for (const m of stripped.matchAll(Z_DECL)) {
    const value = m[1].trim();
    if (!/var\(--z-/.test(value)) {
      throw new Error(`${where} hardcodes z-index: ${value}; use a --z-* token`);
    }
  }
  for (const m of stripped.matchAll(TOKEN_REF)) {
    const name = `--${m[1]}`;
    if (!light.has(name)) throw new Error(`${where} references undeclared token ${name}`);
  }
}

const utilities = css.split('/* Shared utilities */')[1];
if (!utilities || !utilities.trim()) {
  throw new Error('shared utilities section missing in tokens.css');
}
checkStyleText(utilities, 'tokens.css utilities');

function checkHeadings(text, where) {
  // Page titles stay h2 with the shared class; h1 never appears in views.
  if (/<h1[\s>]/.test(text)) {
    throw new Error(`${where} uses <h1>; page titles are h2.libref-page-title`);
  }
  for (const m of text.matchAll(/<h2([^>]*)>/g)) {
    if (!/libref-page-title/.test(m[1])) {
      throw new Error(`${where} uses bare <h2>; apply class libref-page-title`);
    }
  }
  // Heading sizes live in tokens.css; scoped overrides would fork the scale.
  const styles = [...text.matchAll(/<style[^>]*>([\s\S]*?)<\/style>/g)].map((m) => m[1]).join('\n');
  if (/(^|[\s,{])h[2-4]\s*\{[^}]*font-size\s*:/.test(styles)) {
    throw new Error(`${where} overrides heading font-size; rely on the shared heading rhythm`);
  }
}

function checkShellLayout(text, where) {
  // Element Plus shells (card/dialog/drawer/result) render an inner body
  // element, so flex/gap on the outer class never spaces the visible content.
  // Layout must live on an inner wrapper or a :deep(body) rule instead.
  const shells = [];
  for (const m of text.matchAll(/<el-(?:card|dialog|drawer|result)\b[^>]*class="([^"]+)"/g)) {
    shells.push(...m[1].split(/\s+/).filter(Boolean));
  }
  if (shells.length === 0) return;
  const styles = [...text.matchAll(/<style[^>]*>([\s\S]*?)<\/style>/g)].map((m) => m[1]).join('\n');
  if (!styles) return;
  for (const cls of new Set(shells)) {
    if (!cls.startsWith('libref-')) continue;
    const escaped = cls.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    for (const rule of styles.matchAll(new RegExp(`\\.${escaped}\\s*\\{([^}]*)\\}`, 'g'))) {
      const body = rule[1];
      if (/\bdisplay\s*:\s*(flex|grid)/.test(body) || /\b(gap|row-gap|column-gap)\s*:/.test(body)) {
        throw new Error(
          `${where} sets flex/gap directly on Element Plus shell class .${cls}; ` +
          'move the layout to an inner wrapper instead',
        );
      }
    }
  }
}

function checkTemplateProps(text, where) {
  // Dialog, form label and sidebar widths are layout tokens; template props
  // must reference them so the visual scale stays in one place.
  for (const m of text.matchAll(/<el-dialog\b[^>]*\bwidth="([^"]+)"/g)) {
    const value = m[1].trim();
    if (!/^var\(--dialog-(sm|md|lg|xl)\)$/.test(value)) {
      throw new Error(`${where} uses dialog width="${value}"; use var(--dialog-sm|md|lg|xl)`);
    }
  }
  for (const m of text.matchAll(/\blabel-width="([^"]+)"/g)) {
    const value = m[1].trim();
    if (!/^var\(--form-label-(sm|md|lg|xl)\)$/.test(value)) {
      throw new Error(`${where} uses label-width="${value}"; use var(--form-label-sm|md|lg|xl)`);
    }
  }
  for (const m of text.matchAll(/<el-aside\b[^>]*\bwidth="([^"]+)"/g)) {
    const value = m[1].trim();
    if (!/^var\(--sidebar-width\)$/.test(value)) {
      throw new Error(`${where} uses aside width="${value}"; use var(--sidebar-width)`);
    }
  }
  for (const m of text.matchAll(/<el-drawer\b[^>]*\bsize="([^"]+)"/g)) {
    const value = m[1].trim();
    if (!/^var\(--dialog-(sm|md|lg|xl)\)$/.test(value)) {
      throw new Error(`${where} uses drawer size="${value}"; use var(--dialog-sm|md|lg|xl)`);
    }
  }
}

function checkFormLayout(text, where) {
  // Every form declares its layout contract: top labels (filter grid),
  // a label-width token (stacked edit form), or an explicit inline
  // toolbar. A stacked form with neither leaves labels shrink-wrapped to
  // their own text, so control columns staircase row by row.
  for (const m of text.matchAll(/<el-form(?![-\w])[^>]*>/g)) {
    const tag = m[0];
    const declared =
      /label-position="top"/.test(tag) ||
      /label-width="var\(--form-label-(?:sm|md|lg|xl)\)"/.test(tag) ||
      /:inline="true"/.test(tag);
    if (!declared) {
      throw new Error(
        `${where} uses <el-form> without label-position="top", a label-width token, or :inline="true"; declare one layout contract`,
      );
    }
  }
  // The scope filter is a field group hosted by its page's single form;
  // carrying its own form nests one layout system inside another.
  if (/ScopeFilter\.vue$/.test(where)) {
    if (/<el-form[\s>]/.test(text)) {
      throw new Error(`${where} must not contain <el-form>; scope fields render inside the host form`);
    }
    if (!/<el-form-item\b/.test(text)) {
      throw new Error(`${where} must render its fields as <el-form-item> elements`);
    }
  }
}

function checkClassPrefix(text, where) {
  // Custom classes stay namespaced; unprefixed names drift out of the system.
  const styles = [...text.matchAll(/<style[^>]*>([\s\S]*?)<\/style>/g)].map((m) => m[1]).join('\n');
  if (!styles) return;
  const stripped = stripComments(styles);
  for (const m of stripped.matchAll(/\.([a-zA-Z][\w-]*)/g)) {
    const name = m[1];
    if (name === 'dark') continue;
    if (name.startsWith('el-')) continue;
    if (!name.startsWith('libref-')) {
      throw new Error(`${where} uses unprefixed class .${name}; prefix custom classes with libref-`);
    }
  }
}

const definedWidths = new Set(
  [...utilities.matchAll(/\.libref-w-([\w-]+)/g)].map((m) => `libref-w-${m[1]}`),
);
const usedWidths = new Map();

function walk(dir) {
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) {
      walk(full);
      continue;
    }
    if (!/\.(vue|ts)$/.test(entry) || entry.endsWith('.d.ts') || entry.endsWith('.spec.ts')) continue;
    const text = readFileSync(full, 'utf8');
    checkStyleText(text, full);
    if (full.endsWith('.vue')) {
      checkFormLayout(text, full);
      checkShellLayout(text, full);
      checkTemplateProps(text, full);
      checkClassPrefix(text, full);
      checkHeadings(text, full);
      for (const m of text.matchAll(/libref-w-[\w-]+/g)) {
        const name = m[0];
        if (!usedWidths.has(name)) usedWidths.set(name, full);
      }
    }
  }
}
walk(root);

for (const [name, where] of usedWidths) {
  if (!definedWidths.has(name)) {
    throw new Error(`${where} uses undefined utility .${name}; declare it in tokens.css`);
  }
}

console.log('design tokens: ok');
