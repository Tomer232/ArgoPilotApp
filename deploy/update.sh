#!/usr/bin/env bash
# Deploy one commit on the EC2 instance with Docker Compose. The deploy workflow copies this
# folder's files to the server and runs it there:
#   printf '%s' "<db password>" | sudo DOCKERHUB_USER=<user> AWS_S3_BUCKET=<bucket> AWS_REGION=<region> bash update.sh <commit sha>
# It works on a clean instance (installs only Docker) and on one deployed many times.
# The password comes on stdin, never as an argument.

set -euo pipefail

STACK=/opt/agropilot/stack
HERE="$(cd "$(dirname "$0")" && pwd)"
NORTH_BLOCK=c8f3d1b0-4d2e-5a1b-8b22-1d6e3f702002

# Stop with a one-line message unless we are root and every value has the right shape.
check_arguments() {
  [ "$(id -u)" = "0" ] || { echo "Run as root."; exit 1; }
  [[ "${1:-}" =~ ^[0-9a-f]{40}$ ]] || { echo "Not a full commit sha: ${1:-}"; exit 1; }
  [[ "${DOCKERHUB_USER:-}" =~ ^[a-z0-9]+$ ]] || { echo "DOCKERHUB_USER is not set or is not a user name."; exit 1; }
  [[ "${AWS_S3_BUCKET:-}" =~ ^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$ ]] ||
    { echo "AWS_S3_BUCKET is not set or is not a bucket name."; exit 1; }
  [[ "${AWS_REGION:-}" =~ ^[a-z]{2}(-[a-z]+)+-[0-9]+$ ]] ||
    { echo "AWS_REGION is not set or is not a region name."; exit 1; }
}

# Read the database password from stdin. It goes into a URL, so only plain characters.
read_password() {
  DB_PASSWORD=""
  read -r DB_PASSWORD || true
  [[ "$DB_PASSWORD" =~ ^[A-Za-z0-9_.-]+$ ]] || { echo "No usable database password on stdin."; exit 1; }
}

# Install Docker and Compose if missing, and start Docker now and after every reboot.
install_docker() {
  if ! docker compose version > /dev/null 2>&1; then
    apt-get update -q
    DEBIAN_FRONTEND=noninteractive apt-get install -y -q docker.io docker-compose-v2
  fi
  systemctl enable --now docker
}

# Write one settings file from stdin, readable by root only (Compose runs as root).
write_file() {
  install -D -m 600 /dev/stdin "$STACK/$1"
}

# Write compose.yaml and every settings file from scratch.
# The registry's has no access key: boto3 takes the instance's IAM role.
write_settings() {
  install -D -m 644 "$HERE/compose.yaml" "$STACK/compose.yaml"
  printf 'POSTGRES_PASSWORD=%s\nDOCKERHUB_USER=%s\nTAG=%s\n' "$DB_PASSWORD" "$DOCKERHUB_USER" "$SHA" | write_file .env
  printf 'AWS_S3_BUCKET=%s\nAWS_REGION=%s\n' "$AWS_S3_BUCKET" "$AWS_REGION" | write_file services/registry-service/.env
  write_file services/weather-service/.env < "$HERE/weather.env"
  write_file services/planner-service/.env < "$HERE/planner.env"
  write_file services/frontend/.env.local < "$HERE/frontend.env"
}

# Fail before anything is replaced if a container can't use the instance's IAM role (plot photos).
# The usual cause is the instance's metadata hop limit: containers need 2.
check_aws_role() {
  docker run --rm "$DOCKERHUB_USER/registry-service:$SHA" python -c \
    "import boto3, sys; sys.exit(boto3.Session().get_credentials() is None)" ||
    { echo "A container can't get the instance's IAM role. Is the metadata hop limit 2?"; exit 1; }
}

# Once per server: dump the database, then remove the systemd units and the PostgreSQL container
# from before Compose. The data stays in the volume, which Compose uses next. The old container
# must be gone first: two PostgreSQL servers on one volume would damage it.
retire_old_setup() {
  if docker inspect agropilot-postgres > /dev/null 2>&1; then
    docker start agropilot-postgres > /dev/null
    (umask 077; docker exec agropilot-postgres pg_dump -U postgres -Fc registry > /root/before-compose.dump)
    docker exec -i agropilot-postgres pg_restore -l < /root/before-compose.dump > /dev/null
    echo "Backup: $(ls -l /root/before-compose.dump)"
  fi
  for service in frontend planner weather registry; do
    if [ -f "/etc/systemd/system/agropilot-$service.service" ]; then
      systemctl disable -q --now "agropilot-$service"
      rm "/etc/systemd/system/agropilot-$service.service"
    fi
  done
  systemctl daemon-reload
  if docker inspect agropilot-postgres > /dev/null 2>&1; then
    docker stop -t 60 agropilot-postgres > /dev/null
    docker rm agropilot-postgres > /dev/null
  fi
}

# Set the database password to the deployed one: the image reads POSTGRES_PASSWORD only when
# it fills an empty volume. The SQL goes on stdin, over the container's local socket.
set_database_password() {
  printf "\\\\set pw '%s'\nALTER ROLE registry PASSWORD :'pw';\n" "$DB_PASSWORD" |
    docker compose exec -T db psql -X -q -v ON_ERROR_STOP=1 -U registry -d registry
}

# Start everything and wait until every healthcheck passes; on failure show the logs and stop.
start_stack() {
  docker compose up -d --wait --wait-timeout 60 db
  set_database_password
  docker compose up -d --wait --wait-timeout 180 --remove-orphans ||
    { docker compose ps -a; docker compose logs --tail 40; exit 1; }
}

# Fill an empty database with the demo rows; leave a database that has tables alone.
seed_if_empty() {
  local tables
  tables="$(docker compose exec -T db psql -X -tA -U registry -d registry \
    -c "SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public'")"
  [ "$tables" = "0" ] || return 0
  docker compose exec -T registry python seed.py
}

# Print a url's status and fail unless it is one of the expected ones.
check_url() {
  local code
  code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 20 "$1" || true)"
  echo "$1 -> $code"
  [[ " $2 " == *" $code "* ]]
}

check_arguments "$@"
SHA="$1"
read_password

install_docker
write_settings
cd "$STACK"
docker compose pull -q
check_aws_role
retire_old_setup
start_stack
seed_if_empty

# 404 is a plot with no photo yet; 503 would be an old schema or a broken S3 role (O167).
check_url http://127.0.0.1:8000/v1/farms 200
check_url "http://127.0.0.1:8000/v1/plots/$NORTH_BLOCK/photo" "200 404"
check_url "http://127.0.0.1:8002/v1/plots/$NORTH_BLOCK/plan" 200
check_url http://127.0.0.1:3000/ 200

docker compose ps --format '{{.Service}} {{.Image}} {{.Status}}'
docker image prune -af > /dev/null # older images; a rollback pulls its own again
echo "Deployed ${SHA:0:7}"
