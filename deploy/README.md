# Deploy: AgroPilot on AWS EC2

The whole system runs on one EC2 instance in us-east-1, from the course tutorial `tutorials/aws_intro.md` (which deploys only the registry; here all four services run, Y29).

```
 Browser ──:3000──▶ agropilot-frontend (Next.js, next start)
                         │ server-side only
          ┌──────────────┼──────────────┐
          ▼              ▼              ▼
 127.0.0.1:8000   127.0.0.1:8002   127.0.0.1:8001
 registry          planner ───────▶ weather ──▶ Open-Meteo
     │                │
     │                └──▶ registry
     ├──▶ S3 bucket (plot photos, through the instance's IAM role)
     ▼
 PostgreSQL 17 in Docker (container agropilot-postgres), 127.0.0.1:5432, database "registry"
```

Only the frontend (3000) is reachable from the internet. The registry listens on 127.0.0.1, so `/ui` and `/docs` are reached through an SSH tunnel (see Operate).

| | |
| --- | --- |
| Instance | `i-0547647c9f0195866` (`agropilot-dev-tomer-k`), t3.medium, 20 GB gp3, Ubuntu 24.04, IAM role `tomer-k-agropilot-registry` (S3 photos, no keys on the instance). Replaced `i-0827dc4fd2b9baf72` on 2026-12-21 (O169) |
| Security group | `agropilot-dev-registry-sg`: 22 from my laptop IP only, 3000 and ICMP from anywhere; 8000 is not open (the registry listens on 127.0.0.1, O154) |
| App URL | `http://52.73.120.88:3000`, the Elastic IP (O153), the same after every stop/start |
| Photos | S3 bucket `tomer-k-agropilot-photos` (us-east-1, Block Public Access on); keys `{farm_id}/{plot_id}/photo` |
| Registry API | on the server only: `http://127.0.0.1:8000/v1/...`; from the laptop through `ssh -L 8000:127.0.0.1:8000`, docs at `/docs` |
| Database | container `agropilot-postgres`, image `postgres:17.12` (pinned in `setup.sh`), named volume `agropilot-pgdata`, port 5432 on 127.0.0.1 only; its settings in `/opt/agropilot/postgres.env` (mode 600, root) |
| Code | `/opt/agropilot/app`, a clone reset to the deployed commit, owned by `agropilot` |
| Service account | `agropilot`: system user, no login shell, home `/opt/agropilot` (Y31) |
| Units | `deploy/systemd/agropilot-{registry,weather,planner,frontend}.service` |
| Settings | each service's `.env` (frontend `.env.local`), mode 600, from `.env.example`; the registry's has the generated database password (A69), `AWS_S3_BUCKET` and `AWS_REGION`, and no access key |

## First-time setup (done by hand on 2026-11-22; `setup.sh` now does it)

`setup.sh` does steps 1-4, 7 and 8 and is safe to run on every deploy (it checks each step first); `update.sh` runs it. The steps stay here as the explanation. By hand, run on the instance as `ubuntu`. `as` is `sudo -u agropilot -H env HOME=/opt/agropilot`.

1. Packages: `sudo apt install -y docker.io sqlite3 git curl xz-utils` and `sudo systemctl enable --now docker`; Node.js 22 LTS from the nodejs.org tarball into `/usr/local` (check it with `SHASUMS256.txt`); uv with `curl -LsSf https://astral.sh/uv/install.sh | sudo env UV_INSTALL_DIR=/usr/local/bin UV_NO_MODIFY_PATH=1 sh`.
2. Account: `sudo useradd --system --create-home --home-dir /opt/agropilot --shell /usr/sbin/nologin agropilot`.
3. Code: `as git clone https://github.com/Tomer232/ArgoPilotApp.git /opt/agropilot/app`.
4. Database: write `/opt/agropilot/postgres.env` (mode 600, root) with only `POSTGRES_PASSWORD=<random>`, the password of the image's superuser `postgres`; `setup.sh` writes a new random one on every run. The image reads it only the first time it fills an empty volume, and nothing ever logs in with it: the superuser is used only through `docker exec` on the container's local socket, which the image trusts. Then `sudo docker run -d --name agropilot-postgres --restart unless-stopped -p 127.0.0.1:5432:5432 -v agropilot-pgdata:/var/lib/postgresql/data --env-file /opt/agropilot/postgres.env postgres:17.12`. Then, as `postgres` through `sudo docker exec -i agropilot-postgres psql -U postgres -d postgres`: a password from `openssl rand -hex 24`, `CREATE ROLE registry LOGIN PASSWORD '...'` and `CREATE DATABASE registry OWNER registry`. `registry` owns its database and is not a superuser. Never print the password.
5. Settings: write `DATABASE_URL=postgresql+psycopg://registry:<password>@127.0.0.1:5432/registry?connect_timeout=3&options=-c%20statement_timeout%3D5000`, `AWS_S3_BUCKET=...` and `AWS_REGION=...` to `services/registry-service/.env`; copy `.env.example` to `.env` for weather and planner, and to `.env.local` for the frontend (the defaults point at 127.0.0.1). `chmod 600` all four.
6. Dependencies: `uv sync --frozen --no-dev` in each Python service; `npm ci && npm run build` in `services/frontend`.
7. Demo data: `.venv/bin/python seed.py` in `services/registry-service` (refuses if any table exists).
8. Units: copy `deploy/systemd/*.service` to `/etc/systemd/system/`, `sudo systemctl daemon-reload`, `sudo systemctl enable --now agropilot-registry agropilot-weather agropilot-planner agropilot-frontend`. The tutorial's old `registry.service` was disabled and removed (A70).

## Deploy a new version of main

Merging a pull request into `main` deploys it: the `deploy` workflow (`.github/workflows/deploy.yaml`) runs on every push to `main`.

```
merge PR into main
  -> GitHub Actions "deploy" (runner)
       1. checkout the merged commit
       2. AWS: describe the instance by id; start it if stopped; wait for running; read its public IP
       3. AWS: open port 22 for the runner's IP /32 (description github-deploy-<run id>), keep the rule id
       4. wait for SSH (ssh-keyscan, retry)
       5. scp deploy/setup.sh and deploy/update.sh to /tmp/agropilot-deploy/
       6. ssh: pipe DB_PASSWORD into  sudo AWS_S3_BUCKET=.. AWS_REGION=.. bash /tmp/agropilot-deploy/update.sh <sha>
            update.sh: check the bucket and region -> read the password from stdin
                       -> setup.sh (idempotent; Docker and the PostgreSQL container)
                       -> git fetch origin <sha> and reset to it
                       -> write the 4 settings files -> dependencies -> build -> restart -> health checks
                       -> check the live commit equals the sha
       7. always (also on failure or cancel): revoke the port 22 rule by its id
```

The port 22 rule for the runner exists only during a run. The workflow never stops the instance.

Names set in the repository settings (values are never written here):

| Kind | Name | Holds |
| --- | --- | --- |
| Secret | `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | key of the IAM user `tomer.k-github-deploy` (describe and start our instance, open and close rules on our security group, nothing else) |
| Secret | `EC2_SSH_KEY` | the `.pem` for user `ubuntu` |
| Secret | `DB_PASSWORD` | the password of the PostgreSQL role `registry`; `setup.sh` sets the role's password to it on every run |
| Variable | `EC2_INSTANCE_ID`, `EC2_SG_ID` | the instance and its security group |
| Variable | `AWS_REGION` | `us-east-1`: the region of the AWS CLI calls on the runner, and the bucket's region in the registry's `.env` |
| Variable | `AWS_S3_BUCKET` | the plot photo bucket, written to the registry's `.env`; the instance reaches it through its IAM role, so no access key is written anywhere |

- **Deploy:** merge the pull request.
- **Deploy by hand, without a merge:** Actions tab, workflow `deploy`, "Run workflow" (or `gh workflow run deploy.yaml --ref main`). Another branch works too (`--ref p3`): `update.sh` fetches the run's own commit, not only `main`.
- **Roll back:** re-run an older successful `deploy` run (`gh run rerun <run id>`). Only commits that already contain this `update.sh` and `setup.sh` can be rolled back to, because the scripts come from the commit being deployed.
- **Emergency, GitHub Actions down:** on the server, `sudo cp /opt/agropilot/app/deploy/setup.sh /opt/agropilot/app/deploy/update.sh /tmp/ && sudo sed -n 's#^DATABASE_URL=.*://[^:]*:\([^@]*\)@.*#\1#p' /opt/agropilot/app/services/registry-service/.env | sudo AWS_S3_BUCKET=<bucket> AWS_REGION=us-east-1 bash /tmp/update.sh <sha>` (the password never leaves the server; the scripts run from `/tmp` because `update.sh` resets the clone).

`update.sh` stops at once if `AWS_S3_BUCKET` or `AWS_REGION` is missing. It resets the code to the commit, writes the four settings files from scratch, installs the locked dependencies, seeds an empty database, rebuilds the frontend, restarts the four units, waits until each answers 200 (up to about a minute; the registry on `/health` and `/v1/farms`, which proves the database), checks that North block's photo route answers 200 or 404 and not 503 (proves the schema has `plot_photos` and the S3 role works) and checks that the live commit is the one it was given.

## PostgreSQL in Docker

`setup.sh` installs `docker.io` from Ubuntu and keeps one container, `agropilot-postgres`, on every run:

- writes `/opt/agropilot/postgres.env` from scratch, with a new random password for the image's superuser `postgres` (used only when the volume is first filled; never used to log in);
- creates the container if it is missing; if it runs a different image tag than the one pinned in `setup.sh`, stops and removes it and creates it again on the same volume, so the data stays; starts it if it is stopped;
- waits (up to about 2 minutes) until `pg_isready` answers over TCP inside the container, or fails the deploy;
- as `postgres` through `docker exec` (psql on stdin): creates the role `registry` and the database `registry` (owned by it) if missing, and sets the role's password to `DB_PASSWORD` on every run.

Seeding is done by `update.sh`, not `setup.sh`: only after the code is on the run's commit and its packages are installed, and only if the database has no tables. A fresh clone is on `main`, so seeding earlier would create the schema of `main`, not of the commit being deployed (this happened on the first clean-instance run from `p3`: no `plot_photos` table).

Roles: `registry` is a plain login role that owns its database, and is what the service connects with over 127.0.0.1:5432. It is not a superuser. The superuser `postgres` is reached only through `docker exec` on the instance.

The data lives in the named volume `agropilot-pgdata`, so it survives a restart, a recreate of the container and a reboot (`--restart unless-stopped`). Changing the pinned tag to a newer 17.x patch is safe. A major version (18) cannot read a 17 data folder: that needs a dump and a restore, and is out of scope here.

`setup.sh` does not install or remove the apt `postgresql` package. An old instance that still has apt PostgreSQL listening on 5432 would clash with the container's port. Our plan replaces that instance with a new, clean one, so `setup.sh` does not handle this case.

## Operate

```bash
systemctl status 'agropilot-*'                 # all four
journalctl -fu agropilot-planner               # one service's log, live
sudo systemctl restart agropilot-frontend      # one service
sudo ss -ltnp | grep -E ':(3000|800[0-2]|5432)' # who listens where
sudo docker ps -a --filter name=agropilot-postgres   # the database container and its state
sudo docker logs --tail 100 -f agropilot-postgres   # its log, live
sudo docker exec -it agropilot-postgres psql -U postgres -d registry   # a psql prompt inside it, as superuser
curl -s http://127.0.0.1:8000/health            # the registry, from the server itself
```

The registry's `/ui` and `/docs` from the laptop, through an SSH tunnel (port 8000 is closed in the security group):

```bash
ssh -i <key>.pem -L 8000:127.0.0.1:8000 ubuntu@<public-ip>
# then open http://localhost:8000/ui and http://localhost:8000/docs
```

Start and stop the instance from the console (filter by the instance id, never by name: the account is shared). After a start, the services and the database container start by themselves, and the address stays the same (Elastic IP, O153). The course also stops the instance automatically 3 times a day, so it may be stopped at any time (O145). An EventBridge Scheduler schedule in AWS, `tomer-k-agropilot-keep-server-on`, starts it again at 08:10 and 16:10 Israel time (second try 30 minutes later), also after a stop by hand; from the 01:00 stop to the morning it stays off (O171). The schedule and its role are the CloudFormation stack `tomer-k-agropilot-keep-server-on`, made from `deploy/keep-server-on.yaml`. To keep the instance off: `aws cloudformation update-stack --stack-name tomer-k-agropilot-keep-server-on --use-previous-template --parameters ParameterKey=State,ParameterValue=DISABLED --capabilities CAPABILITY_NAMED_IAM` (`ENABLED` turns it back on). If SSH times out, your laptop's IP changed (new network): update the port 22 rule to your current IP.

## Found on the first deploy

An unknown plot showed the "Plot not found" page with HTTP 200 in production (404 under `next dev`): the production build prerenders the page, and a rewrite's own `status` is lost. Fixed in O116: the proxy rewrites to an address with no page, and Next.js serves `src/app/not-found.tsx` with 404. Lesson: check HTTP behaviour on `npm run build && npm start`, not only on `npm run dev`.
