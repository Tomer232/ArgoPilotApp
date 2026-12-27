# Deploy: AgroPilot on AWS EC2

The whole system runs on one EC2 instance in us-east-1 as five Docker containers, from the `compose.yaml` in the root of the repo (O174). It is the same file a laptop runs. The server has Docker and settings files, but none of our code.

```
 Browser ──:3000──▶ frontend (Next.js)
                         │ server-side only, on the Compose network
          ┌──────────────┼──────────────┐
          ▼              ▼              ▼
   registry:8000   planner:8002   weather:8001 ──▶ Open-Meteo
     │                │   └──────────▶ weather
     │                └──▶ registry
     ├──▶ S3 bucket (plot photos, through the instance's IAM role)
     ▼
   db:5432 (postgres:17.12) ──▶ volume agropilot-pgdata
```

Only the frontend (3000) is reachable from the internet. The three APIs are published on 127.0.0.1, and the database is not published at all.

| | |
| --- | --- |
| Instance | `i-0547647c9f0195866` (`agropilot-dev-tomer-k`), t3.medium, 20 GB gp3, Ubuntu 24.04, IAM role `tomer-k-agropilot-registry` (S3 photos, no keys on the instance), metadata hop limit 2 (containers need it to use the role; a new instance needs it too: `aws ec2 modify-instance-metadata-options --instance-id <id> --http-put-response-hop-limit 2`). Replaced `i-0827dc4fd2b9baf72` on 2026-12-21 (O169) |
| Security group | `agropilot-dev-registry-sg`: 22 from my laptop IP only, 3000 and ICMP from anywhere; 8000 is not open (the registry is published on 127.0.0.1, O154) |
| App URL | `http://52.73.120.88:3000`, the Elastic IP (O153), the same after every stop/start |
| Photos | S3 bucket `tomer-k-agropilot-photos` (us-east-1, Block Public Access on); keys `{farm_id}/{plot_id}/photo` |
| Registry API | on the server only: `http://127.0.0.1:8000/v1/...`; from the laptop through `ssh -L 8000:127.0.0.1:8000`, docs at `/docs` |
| Database | service `db`, named volume `agropilot-pgdata`, reached only from the other containers |
| Images | `<DOCKERHUB_USERNAME>/<service>:<commit sha>` on Docker Hub, public |
| Files | `/opt/agropilot/stack`: `compose.yaml`, its `.env` (database password, Docker Hub user, commit as `TAG`) and one settings file per service. Written from scratch on every deploy, mode 600, root |
| Users | the Python services run as `agropilot` inside their containers, the frontend as `node`; none as root (Y31) |

## Deploy a new version of main

Merging a pull request into `main` deploys it (`.github/workflows/deploy.yaml`):

```
merge PR into main
  -> job "images": build the four images, push them to Docker Hub tagged with the commit
  -> job "deploy":
       1. AWS: describe the instance by id; start it if stopped; read its public IP
       2. AWS: open port 22 for the runner's IP /32, keep the rule id
       3. scp compose.yaml, update.sh and the settings that are not secret (from .env.example)
       4. ssh: pipe DB_PASSWORD into  sudo DOCKERHUB_USER=.. AWS_S3_BUCKET=.. AWS_REGION=.. bash update.sh <sha>
       5. always (also on failure or cancel): revoke the port 22 rule by its id
```

`update.sh` is safe to run on an empty instance and on one deployed many times:

1. checks its input, installs Docker and Compose if missing, writes `compose.yaml` and the settings files;
2. pulls the images, and checks that a container can use the instance's IAM role. Until here the running system is untouched;
3. starts the database, sets its password to `DB_PASSWORD`, then `docker compose up --wait`: a service that crashes or never becomes healthy fails the deploy and prints the logs;
4. seeds the database only if it has no tables;
5. checks the farms, North block's photo route (200 or 404, not 503) and plan, and the website; removes unused images.

Names set in the repository settings (values are never written here):

| Kind | Name | Holds |
| --- | --- | --- |
| Secret | `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | key of the IAM user `tomer.k-github-deploy` (describe and start our instance, open and close rules on our security group, nothing else) |
| Secret | `EC2_SSH_KEY` | the `.pem` for user `ubuntu` |
| Secret | `DB_PASSWORD` | the password of the PostgreSQL role `registry`; letters, digits and `_ . -` only |
| Secret | `DOCKERHUB_TOKEN` | a Docker Hub access token, Read & Write |
| Variable | `DOCKERHUB_USERNAME` | the Docker Hub account the images belong to |
| Variable | `EC2_INSTANCE_ID`, `EC2_SG_ID` | the instance and its security group |
| Variable | `AWS_REGION` | `us-east-1`: the region of the AWS CLI calls on the runner, and the bucket's region in the registry's `.env` |
| Variable | `AWS_S3_BUCKET` | the plot photo bucket, written to the registry's `.env`; the instance reaches it through its IAM role, so no access key is written anywhere |

- **Deploy by hand:** Actions tab, workflow `deploy`, "Run workflow" (or `gh workflow run deploy.yaml --ref <branch>`).
- **Roll back:** re-run an older successful `deploy` run (`gh run rerun <run id>`), if its commit already deploys with Compose.
- **Never re-run a deploy from before Compose (O174) while the stack is up:** it would start a second PostgreSQL on the same volume and damage the data. First run `sudo docker compose down` in `/opt/agropilot/stack` (never with `-v`).

If the repositories on Docker Hub become private, the server must log in before it pulls: `update.sh` would need a read-only token and a `docker login`.

## The move from systemd (O174)

The first Compose deploy on a server that ran the systemd version dumps the database to `/root/before-compose.dump`, removes the four units and the `agropilot-postgres` container, and starts the stack on the same volume (`retire_old_setup` in `update.sh`). On any other server that function does nothing. Compose then warns that the volume "was not created by Docker Compose"; this is expected. On 2026-12-27 the old code in `/opt/agropilot/app` and `/opt/agropilot/postgres.env` were deleted by hand, because they still held a database password (O178). `uv` and Node.js stay on the server, unused.

## Operate

```bash
cd /opt/agropilot/stack                          # then, with sudo:
docker compose ps                                # all five, with their health
docker compose logs -f planner                   # one service's log, live
docker compose restart frontend                  # one service
docker compose exec db psql -U registry registry # a psql prompt
docker compose down                              # stop everything; the data stays. NEVER add -v
```

The registry's `/ui` and `/docs` from the laptop, through an SSH tunnel (port 8000 is closed in the security group):

```bash
ssh -i <key>.pem -L 8000:127.0.0.1:8000 ubuntu@<public-ip>
# then open http://localhost:8000/ui and http://localhost:8000/docs
```

Start and stop the instance from the console (filter by the instance id, never by name: the account is shared). After a start, the containers start by themselves (`restart: unless-stopped`), and the address stays the same (Elastic IP, O153). The course also stops the instance automatically 3 times a day, so it may be stopped at any time (O145). An EventBridge Scheduler schedule in AWS, `tomer-k-agropilot-keep-server-on`, starts it again at 08:10 and 16:10 Israel time (second try 30 minutes later), also after a stop by hand; from the 01:00 stop to the morning it stays off (O171). The schedule and its role are the CloudFormation stack `tomer-k-agropilot-keep-server-on`, made from `deploy/keep-server-on.yaml`. To keep the instance off: `aws cloudformation update-stack --stack-name tomer-k-agropilot-keep-server-on --use-previous-template --parameters ParameterKey=State,ParameterValue=DISABLED --capabilities CAPABILITY_NAMED_IAM` (`ENABLED` turns it back on). If SSH times out, your laptop's IP changed (new network): update the port 22 rule to your current IP.

## Found on the first deploy

An unknown plot showed the "Plot not found" page with HTTP 200 in production (404 under `next dev`): the production build prerenders the page, and a rewrite's own `status` is lost. Fixed in O116: the proxy rewrites to an address with no page, and Next.js serves `src/app/not-found.tsx` with 404. Lesson: check HTTP behaviour on `npm run build && npm start`, not only on `npm run dev`.
