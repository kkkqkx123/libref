import { flushPromises, mount } from '@vue/test-utils';
import { createMemoryHistory, createRouter } from 'vue-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import GraphView from './GraphView.vue';
import { authStore } from '../stores/auth';
import { scopeStore } from '../stores/scope';

const { apiMock } = vi.hoisted(() => ({ apiMock: vi.fn() }));

vi.mock('../api/client', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api/client')>();
  return { ...actual, api: apiMock };
});

async function mountView() {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/insights/graph', component: { template: '<div />' } }],
  });
  await router.push('/insights/graph?mode=neighbors&entity=demo.Client.connect&library=demo&version=1.0');
  await router.isReady();
  const wrapper = mount(GraphView, { global: { plugins: [router] } });
  await flushPromises();
  return wrapper;
}

beforeEach(() => {
  authStore.mode = 'enforced';
  authStore.ready = true;
  authStore.me = {
    id: 1, name: 'tester', kind: 'human', tenant_id: 'default', roles: [], scopes: ['read'],
  };
  scopeStore.profile = 'usage';
  apiMock.mockReset();
  apiMock.mockImplementation(() =>
    Promise.resolve({
      data: {
        mode: 'neighbors',
        seed: { id: 'api:1', label: 'demo.Client.connect', kind: 'api', source_table: 'api_entities' },
        found: true,
        nodes: [
          { id: 'api:1', label: 'demo.Client.connect', kind: 'api', source_table: 'api_entities', confidence: 'EXTRACTED' },
        ],
        edges: [
          { id: 'edge:1', source: 'api:1', target: 'doc:1', relation: 'mentions', confidence: 'EXTRACTED', source_table: 'doc_api_links' },
        ],
        truncated: false,
        library: 'demo',
        version: '1.0',
        profile: 'usage',
        documents: [],
      },
      requestId: 'r1',
    }),
  );
});

describe('GraphView', () => {
  it('queries the graph with the deep-linked entity and shared profile', async () => {
    await mountView();
    const calls = apiMock.mock.calls.filter((call) => call[0] === '/graph');
    expect(calls.length).toBeGreaterThan(0);
    const params = calls[calls.length - 1][1]?.params;
    expect(params.mode).toBe('neighbors');
    expect(params.entity).toBe('demo.Client.connect');
    expect(params.library).toBe('demo');
    expect(params.version).toBe('1.0');
    expect(params.profile).toBe('usage');
  });
});
