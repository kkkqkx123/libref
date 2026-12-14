#!/usr/bin/env node
// Locks the preview/test seam: the in-memory mock backend and the preview API
// client must stay reachable only from debug surfaces. Production code (views,
// components, stores, router, real client) must never import them, otherwise a
// debug identity could silently ship in a production build.
import { readFileSync, readdirSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

const src = join(fileURLToPath(new URL('..', import.meta.url)), 'src');

// The only production-tracked file allowed to touch the seam: Vite aliases the
// real client to it in preview/mock builds, and production builds never do.
const BRIDGE = 'src/api/client.preview.ts';

function walk(dir, out = []) {
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) {
      walk(full, out);
      continue;
    }
    if (full.endsWith('.ts') || full.endsWith('.vue')) out.push(full);
  }
  return out;
}

function isDebugSurface(relative) {
  return (
    relative === BRIDGE ||
    relative.startsWith('src/mock/') ||
    relative.endsWith('.spec.ts')
  );
}

// Relative specifiers that escape into the mock tree or the preview client,
// plus any bare specifier naming them (there is no path alias for them).
function bannedSpecifier(spec) {
  if (/(^|\/)mock(\/|$)/.test(spec)) return true;
  if (/client\.preview/.test(spec)) return true;
  return false;
}

const problems = [];
for (const file of walk(src)) {
  const relative = file.slice(file.indexOf('src/'));
  if (isDebugSurface(relative)) continue;
  const text = readFileSync(file, 'utf8');
  const specifiers = new Set();
  for (const match of text.matchAll(/from\s+['"]([^'"]+)['"]/g)) {
    specifiers.add(match[1]);
  }
  for (const match of text.matchAll(/import\s*\(\s*['"]([^'"]+)['"]\s*\)/g)) {
    specifiers.add(match[1]);
  }
  for (const spec of specifiers) {
    if (bannedSpecifier(spec)) {
      problems.push(`${relative} imports debug-only module '${spec}'`);
    }
  }
}

if (problems.length > 0) {
  for (const problem of problems) console.error(problem);
  throw new Error(`preview isolation violated by ${problems.length} file(s)`);
}
console.log('preview isolation: ok');
