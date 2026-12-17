import { defineConfig, mergeConfig, type UserConfig } from 'vite';
import viteConfig from './vite.config';

type ViteFactory = (env: { command: 'serve' | 'build'; mode: string }) => UserConfig;

// The app config is a mode-dependent factory (preview alias included); tests run
// it in `test` mode so the preview alias stays off and specs import the preview
// entry directly instead.
const base = (typeof viteConfig === 'function'
  ? (viteConfig as ViteFactory)({ command: 'serve', mode: 'test' })
  : viteConfig) as UserConfig;

// Reuses the app's own Vite pipeline so tests resolve `.vue` files, aliases and
// `import.meta.env` exactly as the production build does. happy-dom keeps the
// suite fast while still providing localStorage, fetch and DOM events.
export default mergeConfig(
  base,
  defineConfig({
    test: {
      environment: 'happy-dom',
      include: ['src/**/*.spec.ts'],
      setupFiles: ['./src/test-setup.ts'],
      restoreMocks: true,
      clearMocks: true,
      unstubGlobals: true,
      // Full element-plus mounts take seconds; wall-clock must gate nothing
      // except as a runaway backstop — assertions stay state-based.
      testTimeout: 30_000,
    },
  }),
);
