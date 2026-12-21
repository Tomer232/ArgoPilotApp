# Test plan

The map of AgroPilot's tests: what each part protects, where the tests are, and what is not covered yet. Updated by the `test` skill after every section.

Last updated: 2026-11-29, after P3 (plot photos in S3, the audit gates in `ci/audit/`, coverage at 100% with the route check).

## How to run

| Suite | Command | Needs |
| --- | --- | --- |
| registry | `cd services/registry-service && uv run pytest -n auto --cov` | nothing (SQLite copy per test, moto for S3); `TEST_DATABASE_URL` (serial, no `-n`) for PostgreSQL |
| weather | `cd services/weather-service && uv run pytest -n auto --cov` | nothing (fake provider) |
| planner | `cd services/planner-service && uv run pytest -n auto --cov` | nothing (fake registry and weather) |
| frontend | `cd services/frontend && npm run coverage` | nothing (pure logic, plus the photo action and route with fakes) |
| audit gates | `uv run --no-project --with pytest pytest ci/audit`; `node --test ci/audit/npm_audit_gate.test.mjs` | nothing (lookups stubbed) |
| e2e | `cd tests/e2e && uv run pytest` | the stack running (`run-stack`); skips when down |

The three Python services and `src/lib` must stay at 100% line and branch coverage, and each Python suite's route check (`tests/route_check.py`) fails if a route is never called.

## Per service

### registry-service
- **Covered:** catalogues (`test_catalogues.py`), farms CRUD (`test_farms.py`), plots CRUD and plot rules (`test_plots.py`), shared errors and query parameters incl. a repeated one (O130) and `/health` 503 with `Retry-After` when the database is gone (O126) (`test_errors.py`), settings (`test_config.py`), seed data, and every seed plot inside the O132 ranges (`test_seed.py`), break-the-API matrix incl. the O132 area/spacing bounds on POST and PATCH, broken databases (also on `/health`) and concurrency (`test_matrix.py`), demo UI strings (`test_ui.py`), and the queries in `repository.py` without HTTP: round trips, unique, required and foreign-key rules, order and filters (`test_db.py`). Plot photos (`test_photo.py`, moto S3): upload and read back, overwrite, the three types, exactly 5 MB and one byte over, early stop on a huge file, empty/missing/wrong-type file, 404 for unknown plot and no photo (S3 not asked), the photo of one plot not served for another, unknown query parameter (the frontend's `?v=` must not reach the registry), 503 on S3 errors, missing bucket, `AWS_S3_BUCKET` unset and a database that can't be opened (S3 untouched), plot deleted mid-upload (404) and a parallel first upload (409); on PostgreSQL only, the `FOR SHARE` lock makes a plot delete wait and lets a second upload lock too.
- **Known gaps:**
  - The PostgreSQL-only lock tests (and `test_plot_write_locks_its_farm`) run only with `TEST_DATABASE_URL`; CI runs SQLite only, so they are checked by hand on a `registry_test` database.
  - Deleting a plot keeps its S3 object (by design so far; the row goes).
  - The file's bytes are not checked against its declared type (a text file sent as `image/png` is stored).

### weather-service
- **Covered:** forecast queries, grid cells, cache, stale answers and 503 (`test_forecast.py`), the Open-Meteo call and bad answers (`test_provider.py`), settings (`test_config.py`), shared errors and a repeated query parameter (O130) (`test_errors.py`).
- **Known gaps:** not reviewed by this skill yet.

### planner-service
- **Covered:** the FAO-56 calculation against the hand-calculated cases, incl. the bucket never going below empty (O99) (`test_engine.py`), the plan endpoint with fake upstreams, incl. the upstream's own reason passed on, trimmed, for any failing status (O127) and cut after 200 characters (O136) (`test_plan.py`), settings (`test_config.py`), shared errors and a repeated query parameter (O130) (`test_errors.py`).
- **Known gaps:** only the parts above were reviewed by this skill.

### frontend (src/lib)
- **Covered:** watering timeline (Y16, Y18, Y19, A63, O104): start time parsing and fallback, watering windows, date arithmetic across month/year/leap day and machine time zones, bar position, labels kept apart by px, the "now" line and notes (`timeline.test.ts`); display formats: durations, weekdays, litres incl. the 10 L edge (O113), area at the O132 bounds, coordinates, forecast time in the phone's zone (Y28), the card's dates under UTC+14/UTC-12, `plural` and one full stop after a service's words (O136) (`format.test.ts`); the overview headline (O105, O125) (`overview.test.ts`); the chart's round mm ticks (O138) (`chart-axis.test.ts`); the card map's OSM tiles: centring, cover, wrap at 180°, both poles cut (O134) (`map-tiles.test.ts`); the choices in the address: `hrefWith`/`hrefWithout` keep the other choices incl. `view` (Y26), a bad `start` dropped (`plan-query.test.ts`); soil-by-feel rows per seed soil, their `start_pct` and word limit (`soil-feel.test.ts`). Plot photos: the file check (types, exactly 5 MB, empty, wrong type named first, exact type match like the registry), the same limits as `photos.py`, upload error messages per status, the image address with `?v=` (`photo.test.ts`); `postForm` and `getStream` incl. timeout (`http.test.ts`); `uploadPlotPhoto` (field `file`, its type kept, the 20 s upload timeout, problems passed on) and `fetchPlotPhoto` (stream with type and `no-store`, no query to the registry, 404/503 passed on with no body, 503 when the registry is down or hangs past 2 s) (`registry.test.ts`). Outside `src/lib`, with fakes: the upload Server Action (no file, a text field, a non-string id, each registry status, `refresh` only on success) (`src/app/plots/[id]/actions.test.ts`) and the photo route handler (`src/app/plots/[id]/photo/route.test.ts`).
- **Known gaps:**
  - Logic that still lives inside components, untestable until moved to `src/lib`: the card's status pill and Today box incl. the capped note (`plot-card.tsx`, Y36, O137), the chart's `chartRows` (`plan-chart.tsx`), the drip-rate guard (`today-recommendation.tsx`, O106), the photo panel's upload flow and broken-image fallback (`photo-card.tsx`; the Playwright `grower-path.spec.ts` and `qa` cover it).
  - The Server Action body size limit in `next.config.ts` is not unit-testable; only a real upload over it (qa) shows it.
  - `proxy.ts` has no unit tests (its 404 is covered by e2e).
  - No contract test that the frontend's `PlanDay` type matches the planner's response model.

## Across services (e2e)

`tests/e2e/test_plot_flow.py`, against the running stack, own `e2e-` rows only:
- a plot created in the registry gets a 7-day plan from the planner (registry + weather);
- the frontend's plot page shows it by name;
- an unknown plot page answers a real 404 (O98, O116); the planner's 404 for an unknown plot;
- the registry refuses a 1 cm² plot on the real database and stores nothing (O132).

`tests/e2e/test_photo_flow.py`, same rules; which test runs depends on the running registry:
- with `AWS_S3_BUCKET` set: a photo uploaded to the registry comes back through the frontend's `/plots/{id}/photo` with its bytes, type and `no-store`, and a second upload replaces it (the other test skips);
- without it: the upload is 503 "Photo storage is not configured" with `Retry-After`, and the registry and the frontend route both answer 404 (the round-trip test skips);
- the frontend's photo route answers 404 for an unknown plot.
- With a bucket, each run leaves one S3 object under its e2e farm's prefix (deleting a plot keeps its object).

## CI tooling

- **Audit gates** (`ci/audit/`): critical by label (any case) or CVSS 9.0 exactly (8.9 passes), the real fixtures, a failed lookup fails closed, GHSA alias and OSV lookups, the highest of all CVSS scores (zero and empty ones skipped), adverse statuses printed but never failing, `GITHUB_TOKEN` sent to GitHub only (`test_uv_audit_gate.py`); npm `via` strings not counted, advisory named by source number without a GHSA url, lookups on stubbed `fetch` incl. an HTTP error (`npm_audit_gate.test.mjs`).

## Known gaps (system-wide)

- e2e can't take a service or the database down; outages are covered by each service's suite with fakes and by `qa`/`qa-live`.
- The production build (`npm run build`) is skipped by `run-all.sh` while the frontend runs on :3000.
