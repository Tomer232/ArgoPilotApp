# Extras

> **NOT PART OF THE REQUIREMENTS.** Everything listed here was built for our own
> learning, testing or measuring, not because a task asked for it. It is kept so we
> know later what we tried, why, and where to find it.

Each entry: what it is, why we made it, where it lives, and how to run it.

## Measurement scripts (P1)

- **What:** `measure_latency.py` measures NFR-1.1 (p95 of every GET at 10 req/s). `hammer.py` pushes rate, table size and a read/write mix until p95 passes 100 ms.
- **Why:** to show NFR-1.1 holds with numbers, and to find where it breaks. `hammer.py` found the ~13,000-plot limit (DECISIONS O48, still open). P2 needs the same kind of numbers (NFR-2.2, NFR-2.3).
- **Where:** `services/registry-service/scripts/`, on `main` (DECISIONS Y12).
- **Run:** from `services/registry-service`. For `measure_latency.py`, start the service first (`uv run uvicorn main:app --port 8000`), then `uv run python scripts/measure_latency.py`. `uv run python scripts/hammer.py` starts its own servers and scratch databases (about 15 minutes; `--only rate|size|mixed` for one test).

## Weather latency script (P2)

- **What:** `measure_latency.py` measures NFR-2.3 (p95 of a fresh forecast at 10 req/s). It fails the run if any measured request called the provider.
- **Why:** to show NFR-2.3 holds with a number (p95 5.7 ms, in the service README).
- **Where:** `services/weather-service/scripts/` (DECISIONS Y12).
- **Run:** from `services/weather-service`, start the service (`uv run uvicorn main:app --port 8001`), then `uv run python scripts/measure_latency.py`.

## Ollama terminal agent (lesson 12)

- **What:** a 47-line chat agent: `qwen3:1.7b` on Ollama, with one tool, `current_date()`.
- **Why:** lesson 12 exercise, to see the agent loop (model asks for a tool, we run it, send the result back).
- **Where:** `experiments/ollama-agent/agent.py`, on `main`.
- **Run:** start Ollama, then `uv run experiments/ollama-agent/agent.py`. Type `exit` to quit.

## `POST /v1/irrigation/volume` (lesson 12)

- **What:** a registry endpoint: `{area_m2, depth_mm}` in, `{volume_liters}` out (DECISIONS O52).
- **Why:** the lesson 12 test prompt for the rule file `.claude/rules/registry-service.md`, and then the code for trying `/code-review`.
- **Where:** branch `exp/irrigation-volume` only. **Never merged**: it would add an unlisted endpoint to the registry, and in P2 irrigation math belongs in the planner.
- **What we learned:** the agent followed the rule but read `gt=0` as "bounded". `/code-review` found that huge inputs returned `200 {"volume_liters": null}` and tiny ones `0.0`. We fixed it with realistic ranges, and sharpened the rule to "a realistic minimum **and** maximum".
- **Run:** `git switch exp/irrigation-volume`, then start the registry and `curl -X POST localhost:8000/v1/irrigation/volume -H 'Content-Type: application/json' -d '{"area_m2": 100, "depth_mm": 5}'`.

## `registry-api` skill (lesson 13)

- **What:** a project skill with our API conventions: `/v1` routes, JSON-array lists, only the spec's fields, PATCH sends only changed fields, problem+json errors with stable codes (405 has none on purpose), tests for every outcome, `uv run pytest` before "done", ask when the spec is silent.
- **Why:** lesson 13 exercise, written with `/skill-creator`, so every agent that touches an endpoint follows the same conventions without being told.
- **Where:** `.claude/skills/registry-api/SKILL.md`. Eval runs go in `.claude/skills/registry-api-workspace/` (not committed).
- **Run:** loads on its own when an agent works on a registry endpoint, or type `/registry-api`.

## `run-stack` skill (P2)

- **What:** a project skill with one script that starts the whole system (registry 8000 on PostgreSQL, weather 8001, planner 8002, frontend 3000), waits for each, checks the registry really reaches PostgreSQL, and prints the links; also `status` and `stop`.
- **Why:** every run, demo and QA pass starts the four services the same way, instead of four terminals typed by hand (DECISIONS O92, O93, A64).
- **Where:** `.claude/skills/run-stack/`. Logs and process ids in `/tmp/agropilot-stack/`.
- **Run:** from the repo root, `bash .claude/skills/run-stack/scripts/stack.sh start` (or `status`, `stop`), or ask Claude to "run the app".

## Frontend unit tests (P2)

- **What:** Vitest for the pure logic in `services/frontend/src/lib` (first suites: `timeline.test.ts`, `format.test.ts`), set up by the `test` skill.
- **Why:** the watering timeline's windows and dates (Y16, A63) are easy to break silently; the pages show the result, not the rule.
- **Where:** `services/frontend/vitest.config.mts`, the `test` script and the `vitest` dev dependency in `package.json` (Vitest 4: Vitest 5 needs `@types/node` 22+, and the frontend pins ^20).
- **Run:** from `services/frontend`, `npm test`.

## `test` and `qa` skills, QA mode (P2)

- **What:** `test` writes the tests for a section and keeps `docs/test-plan.md`; `qa` tries to break a finished section through the running system and writes a report to `docs/qa/`. `run-stack start qa` runs the registry on the throwaway database `registry_qa`.
- **Why:** to find gaps before the reviewer does, without risking the real `registry` data (DECISIONS O94, O100, A67). The first QA run found the bucket going below empty (QA-1).
- **Where:** `.claude/skills/test/`, `.claude/skills/qa/`, `.claude/skills/run-stack/scripts/reset_qa_db.py`; reports in `docs/qa/`.
- **Run:** ask Claude to "test this" or "QA this", or `/test`, `/qa`. QA mode needs `registry_qa` created once and its password in `~/.pgpass` (see the run-stack skill).

## `requirements` skill (P2)

- **What:** a project skill that checks the build against the task's FR/NFR (status and evidence for each) and lists what we built outside the spec, with its form and where it is recorded.
- **Why:** the task says to build only what the spec lists; this shows both gaps and extras on one page before a PR (DECISIONS O101).
- **Where:** `.claude/skills/requirements/` (the page template is in `references/`); its reports go to `docs/requirements/<date>-<task>.html`.
- **Run:** ask Claude Code "/requirements" or "are we in spec?".

## `submit-task` skill (P2)

- **What:** a project skill for the end of a course task: clean-tree check, build, lint, tests, the `requirements` page, NFR numbers (re-measured when stale), judgment-log candidates, and the PR body; it pushes and opens the PR only after the owner's go.
- **Why:** the PR is what gets graded; this makes every number and claim in it checked (DECISIONS O102).
- **Where:** `.claude/skills/submit-task/` (PR body template in `references/`); the body goes to `docs/pr/<task>.md`.
- **Run:** ask Claude Code "/submit-task" or "prepare the PR".

## Frontend extras (P2)

- **What:** a "Table / Chart" switch for the plot page's 7 days (Y26, adds `recharts`); five read-only list pages (`/farms`, `/plots`, `/crops`, `/soils`, `/emitters`) linked from the sidebar with row counts; a plot dropdown in the plot page's title; today's answer for every plot on the home page, with "N of M plots need water today".
- **Why:** the grower should see the whole registry from the app (DECISIONS Y20-Y22). The frontend prompt says "No other pages or features"; the lecturer allows functionality we see fit and need, within reason, so these are a recorded, small deviation.
- **Where:** `services/frontend/src/app/{farms,plots,crops,soils,emitters}/page.tsx`, `src/components/app-nav.tsx`, `list-page.tsx`, `simple-table.tsx`, `plot-switcher.tsx`; the home summary in `src/app/page.tsx`; the chart in `src/components/plan-chart.tsx` and `src/components/ui/chart.tsx`.
- **Run:** start the stack, open http://localhost:3000 and use the sidebar, or the plot name on a plot page.

## Plot cards with real maps (P2)

- **What:** every plot on the Overview and on `/plots` is a card with a real OpenStreetMap map of its area, its status, today's answer and its crop, area, soil and planting date. `/plots` changed from a table to the same cards. Two demo plots on real farmland live only in the production database.
- **Why:** the owner wanted each plot as a card with a map (Y36, Y37). The task asks for a list of farms with their plots that link to the plot page (FR-2.15); the map is beyond it, so it is recorded here.
- **Where:** `services/frontend/src/components/plot-card.tsx`, `src/lib/map-tiles.ts` (with `map-tiles.test.ts`), `formatCoords` in `src/lib/format.ts`, `src/app/page.tsx`, `src/app/plots/page.tsx`; the tile choice is O134.
- **Run:** start the stack and open http://localhost:3000 or http://localhost:3000/plots.

## VS Code debug launcher (P1)

- **What:** one launch configuration that starts registry-service under the Python debugger (uvicorn on 127.0.0.1:8000).
- **Why:** to step through a request in VS Code; it has been tracked since the first commit and changes nothing in the product.
- **Where:** `.vscode/launch.json`.
- **Run:** VS Code, Run and Debug, "registry-service".

## `deploy` and `qa-live` skills, shared test runner (AWS)

- **What:** `deploy` checks that `main` is merged and tested, then deploys it through the GitHub Actions `deploy` workflow (O150; before S8b it ran `deploy/update.sh` over SSH); `qa-live` tries to break the deployed system (API, pages, ports, service account, a small load) without stopping anything (Y38), deletes its own test rows and reports to `docs/qa/<date>-live.md`. `run-all.sh` runs every test suite and is shared by `deploy` and `submit-task`.
- **Why:** deploying by hand has several gates that are easy to skip, and production differs from `next dev` (O116); the account is shared, so both skills touch only our instance, by id (DECISIONS Y34, Y38, O117-O121, A71, A72).
- **Where:** `.claude/skills/deploy/`, `.claude/skills/qa-live/`, `.claude/skills/test/scripts/run-all.sh`.
- **Run:** ask Claude Code "/deploy" or "/qa-live"; the tests alone: `bash .claude/skills/test/scripts/run-all.sh` from the repo root.

## `interview-prep` skill (course)

- **What:** a project skill that checks a task is really finished, drafts the story from the repo, interviews the owner, then writes an English slide deck and a Hebrew study guide for the task's interview on an `interview/<task>` branch.
- **Why:** the owner is interviewed on every task and must explain every part; the deck and guide are built from the repo so every claim points to its source.
- **Where:** `.claude/skills/interview-prep/` (`SKILL.md`, `references/deck-template.html`).
- **Run:** ask Claude Code "/interview-prep".

## e2e test suite (P2)

- **What:** five tests that run against the real, running services: a new plot gets a 7-day plan, its page shows it, an unknown plot page is a real 404, the planner's 404, and the registry refusing an unrealistic plot. They create only `e2e-` rows and delete them.
- **Why:** each service's own suite fakes the others, so nothing checked that the four really work together.
- **Where:** `tests/e2e/` (`pyproject.toml`, `conftest.py`, `test_plot_flow.py`).
- **Run:** start the stack (`bash .claude/skills/run-stack/scripts/stack.sh start`), then `cd tests/e2e && uv run pytest`; it skips itself when the stack is down.

## P2 interview material (course)

- **What:** the slide deck, the Hebrew study guide, the notes and the screenshots used to prepare for the P2 interview.
- **Why:** made with the `interview-prep` skill; kept so the owner can go back over what was explained (plan decision D1: merged in its own PR).
- **Where:** `docs/interview/p2/` (`slides.html`, `study-guide.html`, `notes.txt`, `screenshots/`).
- **Run:** open the HTML files in a browser.

## Plans up to P3 (course)

- **What:** the step-by-step plan for closing P2 and everything before P3 (S1-S9: CI, `main` protection, coverage, audit, deploy on merge, Docker PostgreSQL), and the detailed plan for the deploy pipeline (S8b).
- **Why:** the owner decides every step before it is built; builder agents work from these files and the owner approves each step.
- **Where:** `docs/superpowers/plans/2026-11-25-up-to-p3.md`, `docs/superpowers/plans/2026-11-25-s8b-cd.md`.
- **Run:** nothing to run; read them.

## Plot photo panel in the frontend (P3)

- **What:** a Photo panel on the plot page: upload a JPEG, PNG or WebP photo (up to 5 MB, checked in the browser first), see it, replace it; clear messages for every error, and the plan still renders when S3 is down.
- **Why:** the owner asked for upload from the UI (O159); the S3 tutorial built only the API.
- **Where:** `services/frontend/src/components/plot-photo.tsx`, `photo-card.tsx`, `src/app/plots/[id]/actions.ts`, `src/app/plots/[id]/photo/route.ts`, `src/lib/photo.ts`.
- **Run:** open a plot page; `npm test` covers `src/lib/photo.ts`.

## Route check: every endpoint has a test (P3)

- **What:** each Python service's test run fails if any route and method of its app was never called by a test, and prints a table of routes with how many tests call each (also in the GitHub job summary).
- **Why:** the owner's bar of 100% endpoint coverage (Y39); line coverage can be 100% while a route has no test. It found `/redoc` and `/docs/oauth2-redirect` untested.
- **Where:** `services/*/tests/route_check.py`, wired in each `tests/conftest.py`.
- **Run:** `uv run pytest` in a service (the whole suite).

## Random test order (P3)

- **What:** `pytest-randomly` shuffles the test order on every run and prints the seed.
- **Why:** proves "tests pass in any order" on every CI run (A78) instead of claiming it.
- **Where:** dev dependency in `services/*/pyproject.toml`.
- **Run:** `uv run pytest -n auto`; repeat an order with `--randomly-seed=<seed>`.

## P3 design and plan (course)

- **What:** the P3 design (every owner choice and the reason) and the step list the builder agents worked from.
- **Why:** the owner decides every step before it is built (AGENTS.md "How we work").
- **Where:** `docs/superpowers/specs/2026-11-29-p3-design.md`, `docs/superpowers/plans/2026-11-29-p3.md`.
- **Run:** nothing to run; read them.

## Small P3 additions (found by the requirements check)

- **What:** the registry's `GET /v1/plots/{id}/photo` answers with `Cache-Control: no-store`; the deploy also waits for `/v1/farms` (proves the database), not only `/health`; the Playwright test also checks the empty Photo panel; the audit gates have their own unit tests, run in CI; the coverage table goes to the GitHub job summary (`--cov-report=markdown-append`).
- **Why:** a replaced photo must not come from a cache; `/health` answers without the database; the panel is on the grower's path; a gate that is never tested could pass a critical finding; the coverage number is read on the run page, not in the log.
- **Where:** `services/registry-service/photos.py`, `deploy/update.sh`, `services/frontend/tests/grower-path.spec.ts`, `ci/audit/test_uv_audit_gate.py`, `ci/audit/npm_audit_gate.test.mjs`, `.github/workflows/*-service.yaml`.
- **Run:** part of CI and of every deploy.

## Starting the server after the course's daily stops

- **What:** an EventBridge Scheduler schedule in AWS that starts our EC2 instance after the course's 08:00 and 16:00 stops (O171; it replaced the `keep-server-on` workflow, O170).
- **Why:** the site should be up when a reviewer opens it; the course stops every instance three times a day.
- **Where:** `deploy/keep-server-on.yaml`, the CloudFormation template of the stack `tomer-k-agropilot-keep-server-on`.
- **Run:** by itself while the schedule is `ENABLED` (the stack's `State` parameter).
