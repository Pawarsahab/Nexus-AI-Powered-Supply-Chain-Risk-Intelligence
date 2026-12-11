# NEXUS frontend

Next.js 16 (App Router), TypeScript, Tailwind 4, Recharts and React Flow. Decisions: `../docs/decisions/0012-frontend.md`.

## Run

Start the API first (see the Phase 14 section of `../README.md`), then:

```powershell
npm install
npm run build
npm start          # http://localhost:3001
```

`npm run dev` starts the same site with live reload. The API address is `http://127.0.0.1:8001`; to change it, copy
`.env.example` to `.env.local`. There are no secrets in the frontend.

## Check

```powershell
npm run typecheck
npm run lint
npm test           # unit tests
npm run e2e        # browser tests; needs Docker running, a finished build and Google Chrome
```

The browser tests start their own API (port 8011) and site (port 3101), create temporary users, and delete them and
everything they wrote at the end.

## Layout

```
src/proxy.ts            sends visitors without a session to /login
src/app/api/session     login and logout; keeps tokens in httpOnly cookies
src/app/api/nexus       passes calls to FastAPI and refreshes the access token
src/app/(app)           one folder per page
src/components          tables, filters, charts, map, network view, navigation
src/lib                 API client, types, formatting, roles, scenario and network logic
tests/                  unit tests (Vitest)
e2e/                    browser tests (Playwright, axe)
```
