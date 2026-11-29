#!/usr/bin/env bash
# Deploy one commit on the EC2 instance. Run it there:
#   printf '%s' "<db password>" | sudo AWS_S3_BUCKET=<bucket> AWS_REGION=<region> bash update.sh <commit sha>
# The password comes on stdin (never as an argument); the bucket and region are
# not secrets and come in the environment. The script runs setup.sh from its own
# folder, resets the code to the commit, writes the settings files, installs the
# locked dependencies, rebuilds the frontend, restarts the four services and
# checks that each one answers and that the commit is live.

set -euo pipefail

APP=/opt/agropilot/app
UNITS="agropilot-registry agropilot-weather agropilot-planner agropilot-frontend"
HERE="$(cd "$(dirname "$0")" && pwd)"

# Run a command as the service account, in a given folder.
as_agropilot() {
  local folder="$1"; shift
  sudo -u agropilot -H env HOME=/opt/agropilot NEXT_TELEMETRY_DISABLED=1 sh -c "cd $folder && $*"
}

# Stop with a one-line message unless we are root and got a 40-character sha.
check_arguments() {
  [ "$(id -u)" = "0" ] || { echo "Run as root: sudo bash update.sh <sha>"; exit 1; }
  [ "$#" -eq 1 ] || { echo "Usage: printf '%s' <password> | sudo AWS_S3_BUCKET=<bucket> AWS_REGION=<region> bash update.sh <sha>"; exit 1; }
  [[ "$1" =~ ^[0-9a-f]{40}$ ]] || { echo "Not a full commit sha: $1"; exit 1; }
}

# Stop with a one-line message unless the photo bucket and its region are set and look right.
# Checking the shape also keeps a stray newline or quote out of the .env file.
check_s3_settings() {
  [[ "${AWS_S3_BUCKET:-}" =~ ^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$ ]] ||
    { echo "AWS_S3_BUCKET is not set or is not a bucket name."; exit 1; }
  [[ "${AWS_REGION:-}" =~ ^[a-z]{2}(-[a-z]+)+-[0-9]+$ ]] ||
    { echo "AWS_REGION is not set or is not a region name."; exit 1; }
}

# Read the database password from stdin into DB_PASSWORD (the last line may have no newline).
read_password() {
  DB_PASSWORD=""
  read -r DB_PASSWORD || true
  [ -n "$DB_PASSWORD" ] || { echo "No database password on stdin."; exit 1; }
  export DB_PASSWORD
}

# Write the four settings files from scratch, mode 600, owned by agropilot.
# printf is a shell builtin, so the password never shows in a process list.
# The registry's has no access key: boto3 takes the instance's IAM role.
write_settings() {
  local services="$APP/services"
  local url="postgresql+psycopg://registry:%s@127.0.0.1:5432/registry?connect_timeout=3&options=-c%%20statement_timeout%%3D5000"
  (
    umask 077
    printf "DATABASE_URL=$url\nAWS_S3_BUCKET=%s\nAWS_REGION=%s\n" "$DB_PASSWORD" "$AWS_S3_BUCKET" "$AWS_REGION" |
      install -m 600 -o agropilot -g agropilot /dev/stdin "$services/registry-service/.env"
  )
  install -m 600 -o agropilot -g agropilot "$services/weather-service/.env.example" "$services/weather-service/.env"
  install -m 600 -o agropilot -g agropilot "$services/planner-service/.env.example" "$services/planner-service/.env"
  install -m 600 -o agropilot -g agropilot "$services/frontend/.env.example" "$services/frontend/.env.local"
}

# Wait up to about 60 seconds for a url to answer 200, printing the last status.
wait_for() {
  local code="000"
  for _ in $(seq 1 30); do
    code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "$1" || true)"
    [ "$code" = "200" ] && break
    sleep 2
  done
  echo "$1 -> $code"
  [ "$code" = "200" ]
}

# Fill the empty registry database with the demo rows; leave a database that has tables alone.
# Runs after the code is on this run's commit and its packages are installed, so the schema
# comes from the commit being deployed (a fresh clone is on main, which may be older).
seed_if_empty() {
  local tables
  tables="$(docker exec agropilot-postgres psql -X -tA -U postgres -d registry \
    -c "SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public'")"
  [ "$tables" = "0" ] || return 0
  # The URL goes through the environment (sudo keeps only this name), not a command line.
  export DATABASE_URL="postgresql+psycopg://registry:$DB_PASSWORD@127.0.0.1:5432/registry"
  sudo -u agropilot -H --preserve-env=DATABASE_URL sh -c \
    "cd $APP/services/registry-service && .venv/bin/python seed.py"
}

# Fail unless North block's photo route answers 200 (a photo) or 404 (none yet). It reads the
# plot_photos table, and S3 when there is a photo, so a database seeded with an older schema
# or a broken S3 role is a red deploy (both give 503), not a quiet green one.
check_photo_route() {
  local code
  code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 15 \
    http://127.0.0.1:8000/v1/plots/c8f3d1b0-4d2e-5a1b-8b22-1d6e3f702002/photo || true)"
  echo "photo route (North block) -> $code"
  [ "$code" = "200" ] || [ "$code" = "404" ]
}

check_arguments "$@"
SHA="$1"
check_s3_settings
read_password

bash "$HERE/setup.sh"

# Fetch this run's own commit, so a manual run from a branch other than main works too.
as_agropilot "$APP" git fetch -q origin "$SHA"
as_agropilot "$APP" git reset -q --hard "$SHA"
as_agropilot "$APP" git log --oneline -1

write_settings

for service in registry-service weather-service planner-service; do
  as_agropilot "$APP/services/$service" uv sync --frozen --no-dev -q
done
seed_if_empty
as_agropilot "$APP/services/frontend" "npm ci --no-audit --no-fund --loglevel=error && npm run build"

install -m 644 -o root -g root "$APP"/deploy/systemd/agropilot-*.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable -q $UNITS
systemctl restart $UNITS

wait_for http://127.0.0.1:8000/health
wait_for http://127.0.0.1:8000/v1/farms
check_photo_route
wait_for http://127.0.0.1:8001/health
wait_for http://127.0.0.1:8002/health
wait_for http://127.0.0.1:3000/

LIVE="$(as_agropilot "$APP" git rev-parse HEAD)"
[ "$LIVE" = "$SHA" ] || { echo "Live commit is $LIVE, expected $SHA"; exit 1; }
echo "Deployed ${SHA:0:7}"
