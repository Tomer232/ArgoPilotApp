---
name: deploy
description: Deploy the current main of AgroPilot to our EC2 instance (i-0547647c9f0195866) in the shared course AWS account. Checks the work is merged (clean tree, local main equals origin/main), runs every test suite with the test skill's run-all.sh and, if one fails, says which and why and reruns the failed tests once, then deploys with Docker Compose through the GitHub Actions `deploy` workflow (merge to main, or a manual run) and checks the server runs origin/main. Touches no other AWS resource, ever. Use whenever the user says "/deploy", "deploy", "ship it", "push it to AWS", "update the server", "put main on EC2", or asks to get the latest version live, even if they only say "release".
---

# deploy

Put the merged `main` on our server, and only when it is tested. Every step below is a gate: when one fails, say what failed and why, and stop. Don't fix code inside this skill; fixing is a separate step the owner chooses.

## The shared account (read first)

The AWS account (`228281126655`) belongs to the course; classmates' instances run in it, including another Tomer (`tomer.f`, "tomerf"). We own exactly one instance, one Elastic IP and one security group:

| | |
| --- | --- |
| Instance | `i-0547647c9f0195866` (`agropilot-dev-tomer-k`, t3.medium, 20 GB, us-east-1) |
| Elastic IP | `52.73.120.88` (`eipalloc-0c387a3948acb37fb`) |
| Security group | `sg-0bfad4ab93434f856` |

The old instance `i-02119bbbf95e78e0c` is terminated (O155); never use its id.

- **Confirm the caller first.** Before any other AWS call, run `sts` `GetCallerIdentity`; the `Arn` must be `arn:aws:iam::228281126655:user/tomer.k`. Anything else: stop and tell the owner.
- Every AWS call names the instance by id (`InstanceIds=["i-0547647c9f0195866"]`). Never by name, tag or filter, never a call without an id, never "all instances". Never touch a resource named or tagged `tomer.f`, `tomerf` or another student's name, even to read it on purpose.
- The only AWS calls this skill makes itself are `GetCallerIdentity`, `DescribeInstances` and, when the instance is stopped, `StartInstances` on that id. Never stop, reboot, terminate or modify anything, and never touch the security group or the Elastic IP. The `deploy` workflow opens port 22 for its own runner for the length of a run and always removes that rule; it is the only thing that does. If the emergency SSH path below times out because the owner's IP changed, tell the owner to update the port 22 rule in the console.
- **How to call AWS:** the AWS MCP tool `aws___run_script`, region `us-east-1`. If it asks for a new sign-in, use the Windows AWS CLI, from `/mnt/c`: `"/mnt/c/Program Files/Amazon/AWSCLIV2/aws.exe" --profile turbobid-course --region us-east-1 ...` (its default profile is another account).

## 1. Merged

```bash
git fetch origin
git status --short
git rev-parse --abbrev-ref HEAD
git rev-parse main origin/main
git log --oneline origin/main..HEAD
```

- **Uncommitted or untracked files:** stop, list them grouped by folder. The server pulls `origin/main`, so they would not be deployed anyway; the owner decides what to do with them. Don't commit, stash or discard them.
- **Commits on the current branch that are not on `origin/main`** (the last command lists them): stop and list them. They are not merged, so they would not be deployed.
- **Local `main` differs from `origin/main`:** stop and say which is ahead. If `main` is only behind, offer `git switch main && git pull --ff-only`.
- All clear: the deploy target is `origin/main`'s commit. Say it (short hash and subject).

Run the tests on that commit: if you are not on `main`, `git switch main` first (the tree is clean, so this is safe), and switch back at the end.

## 2. Tests

```bash
bash .claude/skills/test/scripts/run-all.sh
```

It prints one `PASS`/`FAIL`/`SKIP` line per suite with its log file and exits 1 if any did not pass.

- `SKIP frontend-build` means the frontend dev server runs on :3000. Ask the owner whether to stop it (`bash .claude/skills/run-stack/scripts/stack.sh stop frontend`), then run the script again.
- For each `FAIL`: read its log and say **what** failed (test name, or lint rule, or build error) and **why** (the assertion or error message, quoted, and the file and line). One short block per failure.
- Then run only the failed tests once more, to tell a flaky test from a real failure:
  - pytest suites: `(cd services/<service> && uv run pytest -q --lf)`
  - frontend tests: `(cd services/frontend && npx vitest run <failed test file>)`
  - lint or build: run the same command again (`npm run lint`, `npm run build`).
- Report the rerun: **passed on rerun** (flaky: name it, it's still a finding) or **failed again** (real). Either way, **stop** and ask the owner whether to deploy anyway. A real failure means don't deploy, unless the owner says so in plain words.

## 3. The instance

The workflow finds the instance by id and starts it when it is stopped. To look yourself (read-only):

```python
me = await call_boto3(service_name="sts", operation_name="GetCallerIdentity", region_name="us-east-1")
assert me["Arn"] == "arn:aws:iam::228281126655:user/tomer.k", me["Arn"]
r = await call_boto3(service_name="ec2", operation_name="DescribeInstances", region_name="us-east-1",
                     params={"InstanceIds": ["i-0547647c9f0195866"]})
i = r["Reservations"][0]["Instances"][0]
result = {"state": i["State"]["Name"], "ip": i.get("PublicIpAddress")}
result
```

The public IP is the Elastic IP `52.73.120.88` and stays the same after a stop and start (O153). Still read it from the instance as above; if it is ever something else, say so.

## 4. Deploy

Merging into `main` deploys by itself: the `deploy` workflow (`.github/workflows/deploy.yaml`) runs on every push to `main`. It builds the four images and pushes them to Docker Hub tagged with the commit, copies `compose.yaml`, `deploy/update.sh` and the non-secret settings to the server, and runs `update.sh` over SSH with the database password on stdin. `update.sh` pulls the images, starts the stack with `docker compose up --wait` and seeds the database only when it is empty (O174).

1. Merge the PR once its required checks pass, only after the owner says so.
2. Watch the run: `gh.exe run watch $(gh.exe run list --workflow deploy.yaml --limit 1 --json databaseId --jq '.[0].databaseId') --exit-status`.
3. Deploy without a merge (for example after the course stopped and restarted the instance): `gh.exe workflow run deploy.yaml --ref main`, then watch it as above. `--ref <branch>` also works (it builds and deploys that branch's commit), but this skill deploys `main` only, unless the owner asks for a branch in plain words.
4. Roll back: re-run an older successful `deploy` run, `gh.exe run rerun <run id>`. Only a commit that already deploys with Compose (O174). **Never** re-run an older one while the stack is up: it would start a second PostgreSQL on the same volume.

If a run fails, read its log (`gh.exe run view <run id> --log-failed`), quote the last lines and report. Stop.

### Emergency fallback (only if GitHub Actions is down)

SSH in (port 22 is open to the owner's laptop IP only). This moves the server to a commit whose images are already on Docker Hub; the settings files and the password stay as they are:

```bash
cd /opt/agropilot/stack
sudo sed -i 's/^TAG=.*/TAG=<sha>/' .env
sudo docker compose up -d --wait
```

## 5. Check

The run's summary shows the commit and the link. Then:

```bash
curl -s -o /dev/null -w '%{http_code}\n' --max-time 10 http://<ip>:3000/
```

Done means: the `deploy` run is green, its commit equals `origin/main`'s (the images it runs are tagged with that sha), and the app answers 200 on port 3000 from this machine. The registry (8000) is on 127.0.0.1 only and is not reachable from here (O154); `update.sh` already checked it on the server. The security group should have no `github-deploy-*` rule afterwards.

## Report

- Target commit (hash and subject) and what was on the server before.
- Tests: the summary lines, and any rerun result.
- Instance: caller confirmed, state found, whether it was started, the public IP.
- Result: deployed or stopped at step N, and why.
- Links: `http://<ip>:3000`.
- Suggest running `/qa-live` against the new deploy. Don't run it yourself.
- Last line: remind the owner that the t3.medium costs about $1 a day while it runs, plus about $3.60 a month for the Elastic IP, which is charged even while the instance is stopped (the course pays), and to stop the instance from the console (by its id, `i-0547647c9f0195866`) when nobody needs it; the next deploy starts it again. The course also stops instances by itself three times a day (O145).
