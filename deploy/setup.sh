#!/usr/bin/env bash
# One-time server setup, safe to run on every deploy: each step checks first and
# does nothing when it is already done. Run as root by update.sh, with the
# database password in the environment variable DB_PASSWORD.

set -euo pipefail

APP=/opt/agropilot/app
REPO=https://github.com/Tomer232/ArgoPilotApp.git
NODE_INDEX=https://nodejs.org/dist/latest-v22.x
PG_IMAGE=postgres:17.12
PG_CONTAINER=agropilot-postgres
PG_VOLUME=agropilot-pgdata
PG_ENV=/opt/agropilot/postgres.env

# Run a command as the service account.
as_agropilot() {
  sudo -u agropilot -H env HOME=/opt/agropilot NEXT_TELEMETRY_DISABLED=1 "$@"
}

# Install the packages that are missing, and make sure Docker runs now and after a reboot.
install_packages() {
  local missing=()
  for package in docker.io git curl xz-utils sqlite3; do
    dpkg -s "$package" > /dev/null 2>&1 || missing+=("$package")
  done
  if [ "${#missing[@]}" -gt 0 ]; then
    apt-get update -q
    DEBIAN_FRONTEND=noninteractive apt-get install -y -q "${missing[@]}"
  fi
  systemctl enable --now docker
}

# Install Node.js 22 from nodejs.org into /usr/local, checked with SHASUMS256.txt, unless v22 is there.
install_node() {
  if command -v node > /dev/null && [[ "$(node -v)" == v22.* ]]; then
    return
  fi
  local folder file
  folder="$(mktemp -d)"
  curl -fsSL -o "$folder/SHASUMS256.txt" "$NODE_INDEX/SHASUMS256.txt"
  file="$(grep -o 'node-v22[0-9.]*-linux-x64\.tar\.xz' "$folder/SHASUMS256.txt" | head -n 1)"
  curl -fsSL -o "$folder/$file" "$NODE_INDEX/$file"
  (cd "$folder" && grep " $file\$" SHASUMS256.txt | sha256sum -c -)
  tar -xJf "$folder/$file" -C /usr/local --strip-components=1
  rm -rf "$folder"
}

# Install uv into /usr/local/bin unless it is there.
install_uv() {
  if command -v uv > /dev/null; then
    return
  fi
  curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR=/usr/local/bin UV_NO_MODIFY_PATH=1 sh
}

# Create the service account unless it exists.
create_account() {
  if id agropilot > /dev/null 2>&1; then
    return
  fi
  useradd --system --create-home --home-dir /opt/agropilot --shell /usr/sbin/nologin agropilot
}

# Clone the code unless it is already there.
clone_code() {
  if [ -d "$APP/.git" ]; then
    return
  fi
  as_agropilot git clone -q "$REPO" "$APP"
}

# Write the container's settings file from scratch, mode 600, owned by root, with a new
# random password for the image's superuser "postgres" on every run (32 bytes from
# /dev/urandom as hex; od and head are in coreutils, so no extra package).
# The image uses it only the first time it fills an empty volume. Nothing ever logs in
# with it over TCP: setup.sh talks to the server as postgres through docker exec, on the
# container's local socket, which the image's pg_hba.conf trusts.
write_postgres_env() {
  local password
  password="$(head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n')"
  (
    umask 077
    printf 'POSTGRES_PASSWORD=%s\n' "$password" |
      install -m 600 -o root -g root /dev/stdin "$PG_ENV"
  )
}

# Remove the container if it runs another image tag; the data stays in the named volume.
remove_old_container() {
  local image
  image="$(docker inspect --format '{{.Config.Image}}' "$PG_CONTAINER" 2> /dev/null || true)"
  if [ -n "$image" ] && [ "$image" != "$PG_IMAGE" ]; then
    echo "Replacing $PG_CONTAINER ($image -> $PG_IMAGE) on the same volume."
    docker stop -t 60 "$PG_CONTAINER" > /dev/null
    docker rm "$PG_CONTAINER" > /dev/null
  fi
}

# Create the PostgreSQL container if it is missing, then start it (does nothing if it runs).
# Port 5432 is published on 127.0.0.1 only; the password comes from the env file, not a command line.
start_postgres() {
  remove_old_container
  if ! docker inspect "$PG_CONTAINER" > /dev/null 2>&1; then
    docker run -d --name "$PG_CONTAINER" --restart unless-stopped \
      -p 127.0.0.1:5432:5432 -v "$PG_VOLUME:/var/lib/postgresql/data" \
      --env-file "$PG_ENV" "$PG_IMAGE" > /dev/null
  fi
  docker start "$PG_CONTAINER" > /dev/null
}

# Wait up to about 2 minutes until PostgreSQL accepts connections, or stop with a clear message.
# It asks over TCP (-h 127.0.0.1): on the very first start the image runs a temporary server
# on the socket only, to set up the data folder, and that one must not count as ready.
wait_for_postgres() {
  for _ in $(seq 1 60); do
    if docker exec "$PG_CONTAINER" pg_isready -q -h 127.0.0.1 -U postgres -d postgres; then
      return
    fi
    sleep 2
  done
  echo "PostgreSQL in $PG_CONTAINER is not ready after 2 minutes. See: sudo docker logs $PG_CONTAINER"
  exit 1
}

# Create the role and the database if missing, and set the role's password every run.
# registry is a plain login role that owns its database, not a superuser.
# The SQL goes to psql on stdin (printf is a builtin), so the password is never in a command line.
setup_database() {
  {
    printf "\\\\set pw '%s'\n" "$DB_PASSWORD"
    cat <<'SQL'
SELECT 'CREATE ROLE registry LOGIN'
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'registry') \gexec
ALTER ROLE registry PASSWORD :'pw';
SELECT 'CREATE DATABASE registry OWNER registry'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'registry') \gexec
SQL
  } | docker exec -i "$PG_CONTAINER" psql -X -q -v ON_ERROR_STOP=1 -U postgres -d postgres
}

# Fill the empty registry database with the demo rows; leave a database that has tables alone.
seed_if_empty() {
  local tables
  tables="$(docker exec "$PG_CONTAINER" psql -X -tA -U postgres -d registry \
    -c "SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public'")"
  [ "$tables" = "0" ] || return 0
  as_agropilot sh -c "cd $APP/services/registry-service && uv sync --frozen --no-dev -q"
  # The URL goes through the environment (sudo keeps only this name), not a command line.
  export DATABASE_URL="postgresql+psycopg://registry:$DB_PASSWORD@127.0.0.1:5432/registry"
  sudo -u agropilot -H --preserve-env=DATABASE_URL sh -c \
    "cd $APP/services/registry-service && .venv/bin/python seed.py"
}

[ -n "${DB_PASSWORD:-}" ] || { echo "DB_PASSWORD is not set."; exit 1; }

install_packages
install_node
install_uv
create_account
clone_code
write_postgres_env
start_postgres
wait_for_postgres
setup_database
seed_if_empty
echo "Setup done."
