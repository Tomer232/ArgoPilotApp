---
name: qa-live
description: QA the deployed AgroPilot on our EC2 instance (i-0547647c9f0195866) after a deploy - try to break the live API, website, service-to-service calls and the server itself (exposed ports, service account, secrets, a small load), without stopping anything, then delete its own test rows and report every gap with steps to reproduce in docs/qa/. Fixes nothing and touches no other AWS resource. Use whenever the user says "/qa-live", "QA the deploy", "QA production", "try to break the server", "check the live site", "is the deploy OK", or right after /deploy, even if they only say "test it on AWS".
context: fork
agent: general-purpose
---

# qa-live

The deploy is "done", and your job is to prove it isn't. This is the `qa` skill's mindset (hostile tester, confused grower, flaky network) pointed at the real server, plus what only a deploy can get wrong: what's open to the internet, who the processes run as, where the secrets are.

The owner chose **safe only** (Y38): read anything, write only your own `QA-<date>-` rows, and one small flood per target. Never stop, kill or restart a service or the PostgreSQL container, never change a container's settings, never reboot. Attacks that need one of those go under "Not checked" with the reason "safe only (Y38)". Two more promises: you never touch anything else in the AWS account, and at the end your rows are gone and the seed rows are unchanged (step 6). You report; you don't fix.

## The shared account (read first)

| | |
| --- | --- |
| Account | `228281126655`, our user `tomer.k` |
| Instance | `i-0547647c9f0195866` (`agropilot-dev-tomer-k`, us-east-1); the old `i-0827dc4fd2b9baf72` is terminated (O169) |
| Elastic IP | `52.73.120.88` |
| Security group | `sg-0bfad4ab93434f856` |
| Photo bucket | `tomer-k-agropilot-photos`, reached by the instance role `tomer-k-agropilot-registry` |

- **Confirm the caller first.** Before any other AWS call, run `sts` `GetCallerIdentity`; the `Arn` must be `arn:aws:iam::228281126655:user/tomer.k`. Anything else: stop and tell the owner.
- **How to call AWS:** the AWS MCP tool `aws___run_script`. If it asks for a new sign-in, use the Windows AWS CLI, from `/mnt/c`: `"/mnt/c/Program Files/Amazon/AWSCLIV2/aws.exe" --profile turbobid-course --region us-east-1 ...` (its default profile is another account).
- AWS calls are read-only and always by id: `DescribeInstances` with `InstanceIds=["i-0547647c9f0195866"]`, `DescribeSecurityGroups` with `GroupIds=["sg-0bfad4ab93434f856"]`, and `HeadObject` on our bucket for your own QA plot's key. Never a call without an id, never a name or tag filter, never a write (no start, stop, reboot, rule change or S3 delete through AWS). If the instance is stopped, stop and suggest `/deploy`, which may start it.
- A classmate in the same account is also called Tomer (`tomer.f`, "tomerf"). Never touch a resource named or tagged `tomer.f`, `tomerf` or another student's name.
- Everything else happens over SSH on our instance: `ssh -i ~/.ssh/tomer-us-east-1.pem -o BatchMode=yes ubuntu@<ip> '<command>'` (below: `ssh <ip>`).
- Never print a secret: no `cat` of a `.env`, no `DATABASE_URL`, no password in the report. Check permissions and owners with `stat`/`ls -l`, and secret presence with `grep -c`.
- Never drop or recreate the `registry` database, and never delete or change seed rows. The whole system runs with Docker Compose from `/opt/agropilot/stack` (O174). The database is the container `agropilot-db-1` (postgres:17.12, volume `agropilot-pgdata`, no published port), reached with `sudo docker exec -i agropilot-db-1 psql -U registry -d registry`. Never run `docker compose down`, and never anything with `-v`.
- The registry listens on 127.0.0.1:8000 only and port 8000 is closed (O154). Reach its API through the SSH tunnel of step 2 (`http://127.0.0.1:18000`), or with `ssh <ip> 'curl -s http://127.0.0.1:8000/...'`.

## 1. Know what is deployed

1. `GetCallerIdentity` (must be `user/tomer.k`), then `DescribeInstances` by id: state and public IP (the Elastic IP `52.73.120.88`; anything else is a finding).
2. **Check SSH before anything that needs it:** `ssh <ip> true`. Port 22 allows one address, and the laptop's changes with its network. If it times out, compare `curl -s https://checkip.amazonaws.com` with the port 22 rule. If they differ, stop and ask the owner to approve the new address; don't change the rule yourself. If the host key changed, stop and ask too. The repo is public, so never write the laptop's address in the report.
3. `ssh <ip> "sudo docker ps --format '{{.Names}} {{.Image}}'"`: the tag of our four images is the deployed commit. Compare it with `git fetch origin && git rev-parse origin/main`. If they differ, say so in the report's header: you are testing what runs, not what's merged.
4. Read what "correct" means: the task file's FR/NFR (`curl -s https://raw.githubusercontent.com/alonitac/OzVeruach26/main/tasks/<task>.md`), `DECISIONS.md` (Y29-Y31, O114-O116, O150-O158, O174 are the deploy's own rules; Y32 is superseded by O154), `deploy/README.md`, the services' READMEs, and the latest `docs/qa/` reports (old findings: are they still there in production?).

Create the report now: `docs/qa/<YYYY-MM-DD>-live.md` from the `qa` skill's `references/report-template.md`, with the header line `Live: EC2 i-0547647c9f0195866 at <ip>, commit <hash> (origin/main <hash>)` instead of the stack line. Add each finding and each attack that held as you go.

## 2. Safety net

Open one SSH tunnel for the whole run (registry, weather and planner are all on 127.0.0.1 on the server), save its PID, and kill it by PID at the end:

```bash
ssh -i ~/.ssh/tomer-us-east-1.pem -N -L 18000:127.0.0.1:8000 -L 18001:127.0.0.1:8001 -L 18002:127.0.0.1:8002 ubuntu@<ip> &
```

Before the first write, take a backup on the server and a snapshot here:

```bash
ssh <ip> "sudo sh -c 'docker exec agropilot-db-1 pg_dump -U registry -Fc registry > /root/qa-live-<YYYY-MM-DD>.dump' && sudo ls -l /root/qa-live-<YYYY-MM-DD>.dump"
for p in farms plots crops soils emitters; do curl -s http://127.0.0.1:18000/v1/$p; echo; done > <scratchpad>/before.json
```

These five are every list the registry has. Everything you create is named `QA-<YYYY-MM-DD>-...`, so you can find and delete it at the end.

## 3. The outside view

From this machine, the owner's laptop, the only one allowed on 22 once step 1 passed (O154, O165):

- **Ports.** `curl -s -o /dev/null -w '%{http_code}' --max-time 5 http://<ip>:<port>/` for 3000, 8000, 8001, 8002, 5432 and `nc -zv -w 5 <ip> <port>` for good measure. Expected: 3000 answers; 8000, 8001, 8002, 5432 time out (O114, O154). Read the security group by id and compare its rules with O154 and O165: only 3000 and ICMP (ping, as in the deploy README) open to `0.0.0.0/0`; 22 only to one `/32`; no rule for 8000 and no leftover `github-deploy-*` rule.
- **What the responses leak.** Headers (`curl -sI`): `Server`, `X-Powered-By`, versions. Error bodies: no traceback, no file path, no SQL, no stack in any 4xx/5xx. Is `/docs` meant to be public (Y13 says it came back for the frontend)? Does `/openapi.json` reveal anything it shouldn't?
- **Production build behaviour** (the lesson of O116: `npm run build` differs from `next dev`): every status code the frontend promises: an unknown plot and a non-UUID plot id answer 404, bad query values, a very long query string, `/_next/` paths that don't exist.
- Note what you can't check from here: port 22 from a non-owner IP (it should time out). Put it under "Not checked".

## 4. Attack the system

Work through the `qa` skill's step 3 (read `.claude/skills/qa/SKILL.md`): the API, between-services, frontend and UX attack lists, against `http://<ip>:3000` and the registry through the tunnel, `http://127.0.0.1:18000`. Differences on the live server:

- **Registry, weather and planner are not public.** Use the step 2 tunnel: `http://127.0.0.1:18000`, `:18001` and `:18002`.
- **Plot photos** (S3 through the instance role, no keys on the instance). `GET /v1/plots/<id>/photo` of a plot with no photo answers 404; the frontend's `/plots/<id>/photo` gives the same answer as the registry. Uploads (`POST /v1/plots/<id>/photo`, multipart field `file`) go **only to your own `QA-<date>-` plot** (Y38): a small valid image (201, then the GET returns the same bytes and the plot page shows it), a wrong type and an empty file (422). Note the S3 key from the 201 answer: deleting the plot keeps the object (O157), so it goes under "Left behind" in the report. Never upload to a seed plot.
- **Skip** every `qa` attack that stops or restarts a service or changes its settings (a dead service, the stale forecast): list each under "Not checked", "safe only (Y38)".
- **Weather provider:** keep requests that need new forecast locations under about 20 per run; Open-Meteo is shared by everyone.

Then the server itself:

- **Accounts and files.** `for c in registry weather planner frontend; do sudo docker exec agropilot-$c-1 id -un; done`: `agropilot` three times, then `node`; none is root (Y31, A92). `sudo find /opt/agropilot/stack -name '.env*' -exec stat -c '%a %U %n' {} +`: mode 600, owner root; `grep -c AWS_ACCESS_KEY` on the registry's `.env` is 0 (the role gives the credentials). No `.env` inside an image: `sudo docker exec agropilot-registry-1 ls -a /app`.
- **What listens where.** `sudo ss -ltnp`: 8000, 8001 and 8002 on 127.0.0.1 only, 3000 on every address, no 5432; nothing else unexpected on `0.0.0.0`. `sudo docker ps --format '{{.Names}} {{.Image}} {{.Ports}}'`: five containers, and `agropilot-db-1` publishes no port.
- **Restart settings, read only.** `sudo docker inspect -f '{{.Name}} {{.HostConfig.RestartPolicy.Name}} {{.State.Health.Status}} {{.RestartCount}}' $(sudo docker ps -q)`: every container is `unless-stopped` and `healthy`; `systemctl is-enabled docker` is `enabled`. Crash recovery, a database outage and a reboot are not tried (Y38): list them under "Not checked".
- **Load (keep it small: the course pays for the instance).** One short flood per target, no more: 100 requests, 10 at a time, against the overview page, a plot page and `GET /v1/plots` through the tunnel (`yes <url> | head -100 | xargs -P 10 -n 1 curl -s -o /dev/null -w '%{http_code} %{time_total}\n'`). Never repeat a flood, never loop it, never more than a minute of load in total. Record the status mix and the slowest times. For the NFR latency numbers, measure on the server instead (`ssh <ip>` with a `curl` loop at 10 requests per second against `127.0.0.1`): from the laptop each request carries ~180 ms of round trip to us-east-1. Watch memory on the server (`free -m`) during it. Plot pages call the planner, which calls weather: pick plots whose forecast is already cached.
- **Logs.** `sudo docker compose --project-directory /opt/agropilot/stack logs --since <start time>`: any traceback or error you didn't cause on purpose is a finding.

## 5. Severity

As in the `qa` skill (critical: wrong advice, data loss, security hole; high: requirement broken, crash/500, dead end, impossible number; medium: wrong code or message, confusing screen, decision not followed; low: polish), plus:

- **critical:** a secret readable or printed anywhere, a service running as root, a port open to the world that should not be, data lost or changed.
- **high:** a container without `restart: unless-stopped`, or Docker not enabled at boot; a production status code different from what the decisions promise.

## 6. Put everything back (always, even after a failure halfway)

Go through this list and record each line's result in the report under "Restored":

1. `systemctl is-enabled docker` is `enabled`, and `sudo docker ps` shows all five `agropilot-*` containers `healthy`. You stopped nothing, so anything else is a finding; tell the owner and don't start it yourself.
2. Every `QA-<date>-` row is deleted (plots before farms; a plot's photo row goes with it). List by name through the API to check none are left. Your QA plot's S3 object stays in the bucket (O157; the role cannot delete): record its key under "Left behind", and `HeadObject` it by key if you want proof.
3. The seed rows are unchanged: fetch the same lists as in step 2 and compare with `before.json` (ignoring nothing).
4. The SSH tunnel and any helper process you started are stopped, by PID. Never `pkill -f` a pattern.
5. The backup in `/root/` stays on the server; give its path in the report. If step 3 shows damage, **stop and tell the owner**, with the restore command (`sudo sh -c 'docker exec -i agropilot-db-1 pg_restore -U registry --clean --if-exists -d registry < /root/qa-live-<date>.dump'`); don't restore without their go.
6. `http://<ip>:3000` answers 200 and shows the plots.
7. **Cost check** (read-only, by id): the instance's CPU-credit mode (`DescribeInstanceCreditSpecifications` with `InstanceIds=["i-0547647c9f0195866"]`) and the extra CPU charge for the last 6 hours (CloudWatch `GetMetricStatistics`, namespace `AWS/EC2`, metric `CPUSurplusCreditsCharged`, dimension `InstanceId=i-0547647c9f0195866`, period 3600, `Sum`). Put both in the report. In "unlimited" mode, any charge above 0 is a finding for the owner.

## 7. Report

Finish `docs/qa/<YYYY-MM-DD>-live.md`: the summary counts, every finding with steps anyone can paste (commands with `<ip>`, never a secret), expected with the FR/NFR/decision it comes from, actual (quoted), and area (API / services / UI / UX / server / security / NFR); "Tried and held" grouped by area (add "Server" and "Outside view"); "Restored" from step 6; "Left behind" (the backup path and the QA plot's S3 key); "Not checked".

In the chat: the counts by severity, the top three findings in one line each, whether everything was restored, the cost check, and the report's path. Don't fix anything and don't commit; the owner decides what happens to each finding.

Last line: remind the owner that the t3.medium costs about $1 a day while it runs, plus about $3.60 a month for the Elastic IP (charged even while stopped), and to stop it from the console (by its id, `i-0547647c9f0195866`) when nobody needs it; `/deploy` starts it again. The course also stops instances by itself three times a day (O145).
