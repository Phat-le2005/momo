#!/usr/bin/env bash
# Shared EC2 commands. Environment values are parsed by Compose.
set -Eeuo pipefail
umask 077

infra_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
env_file=${FINRESOLVE_ENV_FILE:-/etc/finresolve/production.env}
state_dir=${FINRESOLVE_STATE_DIR:-/var/lib/finresolve-deploy}
project=${FINRESOLVE_PROJECT:-finresolve-production}
app_services=(worker monitor-worker commerce-worker web commerce-web api commerce-api)

compose() {
    docker compose --project-name "$project" --env-file "$env_file" \
        -f "$infra_dir/docker-compose.yml" -f "$infra_dir/docker-compose.production.yml" "$@"
}

set_release() {
    [[ $1 =~ ^[0-9a-f]{40}$ ]] || { echo "Use a 40-character Git SHA as release tag" >&2; return 1; }
    export RELEASE_TAG=$1
}

prepare_state() {
    install -d -m 700 "$state_dir"
    exec 9>"$state_dir/deploy.lock"
    flock -n 9
}

record_release() {
    printf '%s\n' "$1" > "$state_dir/current.tmp"
    mv -f -- "$state_dir/current.tmp" "$state_dir/current"
}

schema_is_compatible() {
    local service
    for service in api commerce-api; do
        compose run --no-deps --rm -T "$service" python -c '
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from app.db.session import get_engine
with get_engine().connect() as connection:
    current = set(MigrationContext.configure(connection).get_current_heads())
expected = set(ScriptDirectory.from_config(Config("alembic.ini")).get_heads())
raise SystemExit(0 if current == expected else "Database revision does not match release")
' || return 1
    done
}

start_release() {
    compose up -d --no-build --pull never --wait --wait-timeout 240 && \
        bash "$infra_dir/production/smoke.sh"
}
