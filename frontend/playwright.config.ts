import path from "node:path";
import { defineConfig } from "@playwright/test";

/**
 * Browser tests against the production build and the real API and database. They start their own API
 * (port 8011) and frontend (port 3101), so a running NEXUS is left alone. Run `npm run build` first.
 *
 * With E2E_BASE_URL they test a NEXUS that is already running, for example the Docker one. The test users are
 * made through the database, so POSTGRES_PORT and POSTGRES_PASSWORD must be those of that installation.
 */
const running = process.env.E2E_BASE_URL;
const root = path.resolve(__dirname, "..");
export const python = process.env.E2E_PYTHON ?? path.join(root, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");

export default defineConfig({
  testDir: "./e2e",
  globalSetup: "./e2e/global-setup.ts",
  workers: 1,
  timeout: 150_000,
  expect: { timeout: 20_000 },
  reporter: [["list"]],
  outputDir: "./test-results",
  use: { baseURL: running ?? "http://127.0.0.1:3101", ignoreHTTPSErrors: !!running, channel: process.env.E2E_CHANNEL ?? "chrome", viewport: { width: 1440, height: 900 }, trace: "off" },
  webServer: running ? undefined : [
    {
      command: `"${python}" -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8011 --log-level warning`,
      cwd: root, url: "http://127.0.0.1:8011/api/v1/health", timeout: 120_000, reuseExistingServer: true, env: { PYTHONPATH: root, NEXUS_TRACE_SOURCE: "test" },
    },
    {
      command: "npx next start -H 127.0.0.1 -p 3101",
      url: "http://127.0.0.1:3101/login", timeout: 60_000, reuseExistingServer: true, env: { NEXUS_API_URL: "http://127.0.0.1:8011" },
    },
  ],
});
