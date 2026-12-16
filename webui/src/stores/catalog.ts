// Catalog cache: library and version lists with explicit invalidation.
import { reactive } from 'vue';
import { api } from '../api/client';
import type { LibraryRow, VersionRow } from '../api/types';

interface CatalogState {
  libraries: LibraryRow[];
  versionsByLibrary: Record<string, VersionRow[]>;
  loaded: boolean;
}

export const catalogStore = reactive<CatalogState>({
  libraries: [],
  versionsByLibrary: {},
  loaded: false,
});

export async function loadLibraries(ecosystem?: string): Promise<LibraryRow[]> {
  const { data } = await api('/catalog', { params: { ecosystem } });
  if (data.kind !== 'libraries') return catalogStore.libraries;
  const items = data.items;
  catalogStore.libraries = items;
  catalogStore.loaded = true;
  return items;
}

export async function loadVersions(library: string, ecosystem?: string): Promise<VersionRow[]> {
  const { data } = await api('/catalog', { params: { library, ecosystem } });
  if (data.kind !== 'versions') return catalogStore.versionsByLibrary[library] || [];
  const items = data.items;
  catalogStore.versionsByLibrary[library] = items;
  return items;
}

// Distinct ecosystems present in a library list, sorted for stable option
// order. Filter dropdowns derive from the data itself so a newly indexed
// ecosystem (including non-registry scopes) appears without a code change.
export function ecosystemOptions(rows: ReadonlyArray<{ ecosystem?: string | null }>): string[] {
  const seen = new Set<string>();
  for (const row of rows) {
    const eco = row.ecosystem?.trim();
    if (eco) seen.add(eco);
  }
  return [...seen].sort();
}

export function invalidateCatalog(): void {
  catalogStore.libraries = [];
  catalogStore.versionsByLibrary = {};
  catalogStore.loaded = false;
}
