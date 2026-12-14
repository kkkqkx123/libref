#!/usr/bin/env node
// Locks mock coverage: every endpoint the UI calls must have a mock handler,
// and every registered handler must exist in the OpenAPI snapshot. There is no
// non-JSON transport exception in this project; all endpoints go through api().
import { readFileSync, readdirSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

const dir = fileURLToPath(new URL('..', import.meta.url));
const snapshot = JSON.parse(readFileSync(join(dir, 'openapi.snapshot.json'), 'utf8'));

const openapiKeys = new Set();
for (const [path, ops] of Object.entries(snapshot.paths ?? {})) {
  for (const method of Object.keys(ops)) {
    if (['get', 'post', 'put', 'delete', 'patch'].includes(method)) {
      openapiKeys.add(`${method.toUpperCase()} ${path}`);
    }
  }
}

const registered = new Set();
const handlerDir = join(dir, 'src', 'mock', 'handlers');
for (const file of readdirSync(handlerDir)) {
  if (!file.endsWith('.ts')) continue;
  const text = readFileSync(join(handlerDir, file), 'utf8');
  for (const match of text.matchAll(/'(GET|POST|PUT|DELETE|PATCH)\s+([^']+)'/g)) {
    registered.add(`${match[1]} ${match[2]}`);
  }
}

const used = new Set();
function callMethod(after, fallback) {
  // Only inspect the argument list of this call: stop at the next api( call
  // so a following statement cannot leak its method into this one.
  const next = after.search(/\bapi\(\s*'/);
  const head = (next === -1 ? after : after.slice(0, next)).slice(0, 400);
  const found = head.match(/method\s*:\s*'(GET|POST|PUT|DELETE|PATCH)'/);
  return found ? found[1] : fallback;
}

function walk(current) {
  for (const entry of readdirSync(current)) {
    const full = join(current, entry);
    if (statSync(full).isDirectory()) {
      if (entry === 'mock') continue;
      walk(full);
      continue;
    }
    if (!/\.(vue|ts)$/.test(entry) || entry.endsWith('.d.ts') || entry.endsWith('.spec.ts')) continue;
    const text = readFileSync(full, 'utf8');
    for (const match of text.matchAll(/api\(\s*'([^']+)'/g)) {
      used.add(`${callMethod(text.slice(match.index + match[0].length), 'GET')} ${match[1]}`);
    }
  }
}
walk(join(dir, 'src'));

const usedMissing = [...used].filter((key) => !registered.has(key)).sort();
const registeredUnknown = [...registered].filter((key) => !openapiKeys.has(key)).sort();

let failed = false;
if (usedMissing.length > 0) {
  failed = true;
  console.error('Mock coverage: used but unregistered endpoints:');
  for (const key of usedMissing) console.error(`  - ${key}`);
}
if (registeredUnknown.length > 0) {
  failed = true;
  console.error('Mock coverage: registered but not in OpenAPI:');
  for (const key of registeredUnknown) console.error(`  - ${key}`);
}

if (failed) process.exit(1);
console.log(`Mock coverage OK: ${registered.size} registered, ${used.size} used.`);
