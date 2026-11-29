# Frontend

The grower's web page for AgroPilot (port 3000). It lists every farm with its plots, and for one plot shows today's answer first ("Water for 38 min" or "No irrigation today"), then the 7-day plan as a watering timeline and a table or chart. Read-only list pages show the rest of the registry (farms, plots, crops, soils, emitters). A status card says whether each of the three services is up. Next.js 16 (App Router), React 19, Tailwind 4 and shadcn/ui components, styled like the P1 registry dashboard.

The browser never calls the services. Every call to `registry-service`, `weather-service` and `planner-service` is made by the Next.js server while it renders the page, fresh on every load (`cache: "no-store"`). The grower's choices (soil level, trigger, start time) live in the page address, so a plain link or GET form changes them and there is no client-side state.

## Run it

Run these from this folder. You need Node.js (v26 is what this was built with) and the three services running: registry on 8000, weather on 8001, planner on 8002. From the repo root, `bash .claude/skills/run-stack/scripts/stack.sh start` starts all four.

```bash
npm install                     # once
cp .env.example .env.local      # the settings file; .env.local is never committed
npm run dev                     # http://localhost:3000
```

Other commands:

```bash
npm run build                   # production build (also type-checks)
npm run start                   # serve the production build on port 3000
npm run lint                    # ESLint
npm test                        # Vitest, for the logic in src/lib
npm run coverage                # the same tests with a coverage report; src/lib must stay at 100% (O148)
npm audit --omit=dev --audit-level=high   # known vulnerabilities in production packages (O149)
```

**Settings.** All of them are required and live in `.env.local` (the environment wins). If one is missing, the server stops at startup with a line naming it (`src/instrumentation.ts`).

| Variable | Example | Meaning |
| --- | --- | --- |
| `REGISTRY_URL` | `http://127.0.0.1:8000` | Where `registry-service` answers |
| `WEATHER_URL` | `http://127.0.0.1:8001` | Where `weather-service` answers (only its `/health` is called) |
| `PLANNER_URL` | `http://127.0.0.1:8002` | Where `planner-service` answers |
| `REGISTRY_TIMEOUT_SECONDS` | `2` | Wait this long for each registry answer |
| `PLANNER_TIMEOUT_SECONDS` | `20` | Wait this long for a plan. Longer than the planner's own worst case, so its 503 still arrives |
| `HEALTH_TIMEOUT_SECONDS` | `2` | Wait this long for each `/health` |

## UI test (Playwright)

`tests/grower-path.spec.ts` walks the grower's path in a real Chromium: open `/`, open North block, see today's answer ("Water for ..." or "No irrigation today") and the Photo panel's "No photo of this plot yet.". It proves that the five pieces work together and the page renders a plan: registry, weather, planner and the production build of this site.

```bash
npx playwright install chromium   # once (CI adds --with-deps for the system libraries)
npm run test:ui                   # the same as: npx playwright test
npx playwright test --ui          # watch every step
npx playwright show-report        # the HTML report from the last run
```

`playwright.config.ts` starts its own copy of the system, one after the other, each waiting for its `/health` (the site: `/`), on ports that never clash with the stack on 3000 and 8000-8002:

| Port | What |
| --- | --- |
| 8901 | `tests/fake-open-meteo.py`, a stdlib Python server: the same ET0 and rain for every point, for the days starting today |
| 8900 | registry-service on a freshly seeded SQLite file in the system temp folder (`seed_registry.sh`) |
| 8902 | weather-service, with `PROVIDER_BASE_URL` pointing at the fake |
| 8903 | planner-service |
| 3900 | this site: `npm run build && npm run start` |

Every setting is passed as an environment variable, which wins over any `.env`, so no settings file is needed. Open-Meteo and AWS are not needed: the forecast comes from the fake, and the registry gets an empty `AWS_S3_BUCKET` and no credentials (the seeded plot has no photo, so S3 is never called). Needs `uv` and `python3`. In CI the `frontend-ui` job runs it and uploads `playwright-report/` and `test-results/` (traces of a failed run). Vitest only reads `src/`, and Playwright only `tests/`.

## Pages

| Address | What it shows |
| --- | --- |
| `/` | Every farm as a card, with its plots: name, crop, area and today's answer; the header counts the plots that need water today (FR-2.15, Y22) |
| `/plots/{id}` | Today's answer, today's soil water as an upright column, the soil-level and trigger pickers; then the 7-day watering timeline (with a "now" line and notes, Y18-Y19) and the days as a table or a chart (FR-2.16, Y24, Y26) |
| `/plots/{id}?start_pct=37.5&trigger_pct=60&start=05:30&view=chart` | The same, with the grower's choices: soil level today (0-100), trigger (1-99), watering start time (HH:MM, default 06:00; "Now" sets the current time), and `view=chart` for the chart (default: table) |
| `/farms`, `/plots`, `/crops`, `/soils`, `/emitters` | Read-only tables from the registry, linked from the sidebar with row counts; a plot row opens its page (Y20, not in the spec) |

**Plot photo.** Under the plan, a "Photo" panel shows the plot's photo with a "Replace photo" button, or "No photo of this plot yet." with "Upload photo". The browser never calls the registry:

- **Upload:** the file input takes JPEG, PNG or WebP. The browser checks type and size (5 MB, `src/lib/photo.ts`) before sending, then a Server Action (`src/app/plots/[id]/actions.ts`) sends it to `POST /v1/plots/{id}/photo` (`uploadPlotPhoto` in `src/lib/registry.ts`) and refreshes the page. `next.config.ts` raises `experimental.serverActions.bodySizeLimit` to `6mb` (default 1 MB). While it runs the button says "Uploading..." and is disabled. Errors: 422 shows the registry's own text, 409 "Another upload finished first, try again.", 503 "Photo storage is unavailable, try again later.", anything else "Could not upload the photo."
- **Display:** `src/app/plots/[id]/photo/route.ts` fetches `GET /v1/plots/{id}/photo` on the server and streams it with `Cache-Control: no-store`; 404 (unknown plot or no photo) stays 404. The page asks the same route's registry call once, without reading the bytes, to choose between photo and "no photo". After an upload the image address gets `?v=<upload time>`, so the new photo is loaded. If the registry can't answer or the image fails to load, the panel says "Photo unavailable." The plan renders whatever the photo does (its own Suspense).
- `src/proxy.ts`'s matcher `/plots/:id` does not match `/plots/{id}/photo`, so the route handler answers it itself.

What the pages do when something goes wrong:

- **Unknown plot:** `src/proxy.ts` asks the registry before the page renders. A 404 from the registry gives the "Not found" page (`src/app/not-found.tsx`) with HTTP 404, in `next dev` and in the production build (O116). Any other answer lets the page render and handle it.
- **A service down or slow:** the page says what could not be done, in the service's own words, for example "planner-service is not reachable." (FR-2.18). With choices in the address, a "Plan with the default choices" link is offered. The status card marks that service down (FR-2.19).
- **Old forecast:** each day calculated from a stale forecast carries an amber "Stale forecast" label, and today's card says when the weather is from (FR-2.17).

## Files

| Path | What it is |
| --- | --- |
| `src/app/layout.tsx` | The shell: sidebar (phone: top bar) with the name and the status card, and the page panel |
| `src/app/page.tsx` | The overview: every farm with its plots |
| `src/app/{farms,plots,crops,soils,emitters}/page.tsx` | The list pages (Y20) |
| `src/app/plots/[id]/page.tsx` | The plot page |
| `src/app/not-found.tsx` | The 404 page for any address with no page and for an unknown plot (O116) |
| `src/proxy.ts` | The unknown-plot check before `/plots/{id}` renders |
| `src/components/` | One file per part of the page (`today-recommendation`, `soil-column`, `week-plan`, `timeline-bar`, `run-list`, `plan-chart`, `plan-controls` with the pickers, the Table/Chart switch and the "Updating" spinner, ...), the navigation (`app-nav`, `mobile-nav`, `plot-switcher`) and the shared `panel`, `pill`, `page-header`, `simple-table` |
| `src/components/ui/` | shadcn/ui components (`button`, `card`, `alert`, `badge`, `input`, `table`, `select`, `sheet`, `separator`, `chart`), added with `npx shadcn add`; `chart` brings `recharts` |
| `src/lib/http.ts` | The only code that sends requests: `getJson` and `postForm` never throw, they return the data or a Problem that names the service; `getStream` passes a body (the photo) on as it is |
| `src/lib/photo.ts` | The photo's file check, its address and the upload error messages |
| `src/app/plots/[id]/actions.ts`, `photo/route.ts` | The photo upload (Server Action) and the photo itself (route handler) |
| `src/components/plot-photo.tsx`, `photo-card.tsx` | The Photo panel: the server half asks whether there is a photo, the client half shows it and uploads |
| `src/lib/registry.ts`, `planner.ts`, `health.ts` | One function per service call, with the answer's types |
| `src/lib/config.ts` | Reads and checks the settings |
| `src/lib/format.ts`, `timeline.ts`, `plan-query.ts`, `soil-feel.ts` | Display helpers, the timeline's windows and notes, the address with the grower's choices, the soil-feel rows per soil |
| `src/lib/use-now.ts` | The phone's clock on the timeline, read in the browser every minute (Y18) |
| `src/app/globals.css` | The colors: one meaning each (water blue, leaf green, soil brown, stale amber, alarm red) plus the brand green |
