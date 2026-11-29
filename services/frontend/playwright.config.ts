// Playwright settings for the UI test (tests/*.spec.ts). It starts its own copy of the whole
// system on its own ports, so it never touches the stack on 3000 and 8000-8002:
//   8901 fake Open-Meteo, 8900 registry (fresh SQLite), 8902 weather, 8903 planner, 3900 frontend.
// Every setting is an environment variable here; the environment wins over any .env file.
// No AWS settings: the seeded plot has no photo, so no call to S3 is ever made.
import os from "node:os";
import path from "node:path";
import { defineConfig, devices } from "@playwright/test";

const SERVICES = path.join(__dirname, "..");
const DATABASE = path.join(os.tmpdir(), "agropilot-ui-test", "registry.db");
const FAKE_OPEN_METEO = "http://127.0.0.1:8901";
const REGISTRY = "http://127.0.0.1:8900";
const WEATHER = "http://127.0.0.1:8902";
const PLANNER = "http://127.0.0.1:8903";
const FRONTEND = "http://127.0.0.1:3900";

// On a laptop a server already on its port is used as it is; in CI every one starts fresh.
const reuseExistingServer = !process.env.CI;

export default defineConfig({
  testDir: "./tests",
  forbidOnly: !!process.env.CI,
  retries: 0,
  reporter: [["list"], ["html", { open: "never" }]],
  use: {
    baseURL: FRONTEND,
    trace: "retain-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  // Started one after the other, in this order; each must answer its url before the next starts.
  webServer: [
    {
      command: "python3 tests/fake-open-meteo.py 8901",
      url: `${FAKE_OPEN_METEO}/health`,
      reuseExistingServer,
    },
    {
      command: `mkdir -p "${path.dirname(DATABASE)}" && bash seed_registry.sh "${DATABASE}" && uv run uvicorn main:app --port 8900`,
      cwd: path.join(SERVICES, "registry-service"),
      url: `${REGISTRY}/health`,
      env: {
        DATABASE_URL: `sqlite:///${DATABASE}`,
        AWS_S3_BUCKET: "", // empty beats a .env bucket: the photo routes answer 503 before any S3 call
      },
      reuseExistingServer,
    },
    {
      command: "uv run uvicorn main:app --port 8902",
      cwd: path.join(SERVICES, "weather-service"),
      url: `${WEATHER}/health`,
      env: {
        PROVIDER_BASE_URL: `${FAKE_OPEN_METEO}/v1/forecast`,
        PROVIDER_API_KEY: "",
        PROVIDER_TIMEOUT_SECONDS: "3",
        PROVIDER_RETRIES: "0",
        PROVIDER_RETRY_PAUSE_SECONDS: "0",
        FRESH_HOURS: "3",
        MAX_STALE_HOURS: "24",
      },
      reuseExistingServer,
    },
    {
      command: "uv run uvicorn main:app --port 8903",
      cwd: path.join(SERVICES, "planner-service"),
      url: `${PLANNER}/health`,
      env: {
        REGISTRY_URL: REGISTRY,
        WEATHER_URL: WEATHER,
        REGISTRY_TIMEOUT_SECONDS: "2",
        WEATHER_TIMEOUT_SECONDS: "12",
      },
      reuseExistingServer,
    },
    {
      command: "npm run build && npm run start -- -p 3900",
      url: FRONTEND,
      timeout: 300_000, // the production build takes a while
      env: {
        REGISTRY_URL: REGISTRY,
        WEATHER_URL: WEATHER,
        PLANNER_URL: PLANNER,
        REGISTRY_TIMEOUT_SECONDS: "2",
        PLANNER_TIMEOUT_SECONDS: "20",
        HEALTH_TIMEOUT_SECONDS: "2",
      },
      reuseExistingServer,
    },
  ],
});
