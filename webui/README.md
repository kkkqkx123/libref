# libref webui

Vue 3 + Element Plus single-page app. The Python service is the only backend;
this project never talks to any other layer. Wire types are generated from the
backend's OpenAPI document (`npm run gen:api`); no field lists are mirrored by
hand.

## Develop

```sh
npm install
npm run dev        # serves on :5173, calls the API at VITE_API_BASE
npm run dev:mock   # same entry point under the legacy `mock` mode name
npm run dev:preview # same UI against the in-repo preview backend, no service needed
```

`VITE_API_BASE` defaults to the same origin in production builds and points at
`http://127.0.0.1:8001` under `.env.development` (the service allows CORS in dev,
so no dev proxy is configured).

## Verify

```sh
npm test           # vitest: unit and component specs under src/**/*.spec.ts
npm run check      # vue-tsc, message catalogue check, design token check
npm run build      # type check then production build into dist/
### Preview mode

```sh
npm run dev:preview   # develop against the in-memory preview backend
npm run build:preview # production bundle wired to the preview backend
```

Preview mode swaps `src/api/client` for `src/api/client.preview` at build time
(Vite `--mode preview`, with `--mode mock` kept as a legacy alias), so pages run
unchanged against seed data that resets on reload.
Scenario switches live in the URL or localStorage: `?scenario=slow|error|empty`,
`?fail=<domain>` (catalog, insight, discovery, jobs, review, admin, auth, health; health degrades readiness instead of failing requests),
`?latency=<ms>` and `?auth=enforced`. Design: `docs/plan/frontend/mock-api.md`.
npm run gen:api    # export the OpenAPI snapshot and regenerate src/api/schema.d.ts
npm run check:api  # regenerate into a temp dir and verify both files are current
```

Specs sit next to the code they cover and are type-checked by `vue-tsc` along with
everything else. Pure predicates (permission gates, role combinations, the
navigation table) are tested directly; components are mounted with element-plus
left real unless a dialog needs its inputs driven, in which case only the widgets
under test are stubbed. Rationale and coverage map: `docs/plan/frontend-testing.md`.

`gen:api` runs `tools/export_openapi.py` from the repository root, which builds the
app object directly — no backend has to be running. The snapshot, generated
`schema.d.ts` and the thin aliases in `src/api/types.ts` are versioned. The
request wrapper in `src/api/client.ts` takes paths, query strings, bodies and
responses from the generated `paths` interface, so a backend field change fails
`vue-tsc`. `npm run check` includes `check:api`, and
`tests/integration/test_openapi_contract.py` requires every route to declare a
named object response schema. A reachable backend at `LIBREF_BASE_URL` is used
only when the offline export is unavailable.

## Deploy

The image builds `dist/` in a Node stage and the Python service serves it with a
last-resort SPA fallback, so no manual copy is needed in the compose stack.
For nginx-side static delivery, copy `dist/` to the nginx root and use
`deploy/nginx.static.conf.example`; the backend must serve the same artifact
for client-side deep links. A missing directory or `index.html` keeps pure-API
mode with a startup warning.
