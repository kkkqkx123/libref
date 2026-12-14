// The single mutable dataset backing the mock API.
// Handlers and the semantic spec share this module, so writes are visible to
// the next read. Reloading the page reseeds everything.
import { createSeed, type Seed } from './fixtures';

export type MockStore = Seed & {
  requestCount: number;
  quotaDenials: number;
  bootTime: number;
  generation: number;
};

function instantiate(): MockStore {
  return { ...createSeed(), requestCount: 0, quotaDenials: 0, bootTime: Date.now(), generation: 1 };
}

let current: MockStore = instantiate();

export function getStore(): MockStore {
  return current;
}

export function resetStore(): MockStore {
  current = instantiate();
  return current;
}
