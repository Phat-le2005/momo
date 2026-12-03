#!/usr/bin/env bash
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"

database_backup() {
    local dest=$1 work service
    [[ "$dest" = /* && ! -e "$dest" ]] || { echo "Use a new absolute backup path" >&2; return 1; }
    install -d -m 700 "$(dirname -- "$dest")" || return 1
    work=$(mktemp -d "${dest}.incomplete.XXXXXX") || return 1
    for service in db commerce-db; do
        compose exec -T "$service" sh -ec '
            export PGPASSWORD=$POSTGRES_PASSWORD
            exec pg_dump -h 127.0.0.1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc
        ' > "$work/$service.dump" || return 1
        test -s "$work/$service.dump" || return 1
    done
    compose run --quiet-pull --no-deps --rm -T commerce-api \
        tar -czf - -C /var/lib/finshop/private_receipts . > "$work/receipts.tar.gz" || return 1
    tar -tzf "$work/receipts.tar.gz" >/dev/null || return 1
    printf '%s\n' "$RELEASE_TAG" > "$work/release" || return 1
    (cd "$work" && sha256sum db.dump commerce-db.dump receipts.tar.gz release > SHA256SUMS) || return 1
    mv -T -- "$work" "$dest" || return 1
    printf 'Backup complete %s\n' "$dest"
}

database_restore() {
    local src=$1 service
    [[ $project =~ ^finresolve-recovery-[a-z0-9-]+$ ]] || {
        echo "Restore requires a new FINRESOLVE_PROJECT=finresolve-recovery-..." >&2
        return 1
    }
    [[ -z $(docker ps -aq --filter "label=com.docker.compose.project=$project") &&
       -z $(docker volume ls -q --filter "label=com.docker.compose.project=$project") ]] || {
        echo "Restore project already has containers or volumes" >&2
        return 1
    }
    (cd "$src" && sha256sum --check --strict SHA256SUMS)
    [[ $(cat "$src/release") == "$RELEASE_TAG" ]] || {
        echo "Restore the release recorded in the backup" >&2; return 1;
    }
    compose pull --policy missing api commerce-api db commerce-db
    compose up -d --no-build --wait --wait-timeout 120 db commerce-db
    for service in db commerce-db; do
        compose exec -T "$service" sh -ec '
            export PGPASSWORD=$POSTGRES_PASSWORD
            exec pg_restore -h 127.0.0.1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" \
                --exit-on-error --single-transaction --no-owner --no-privileges
        ' < "$src/$service.dump"
    done
    compose run --no-deps --rm -T commerce-api tar -xzf - \
        --no-same-owner -C /var/lib/finshop/private_receipts < "$src/receipts.tar.gz"
    schema_is_compatible
    echo "Restore verified against release schema. Validate in recovery project before cutover."
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
    operation=${1:?Usage: database.sh backup|restore COMMIT_SHA ABSOLUTE_PATH}
    set_release "${2:?Missing release SHA}"
    path=${3:?Missing backup path}
    prepare_state
    case "$operation" in
        backup)
            [[ $(cat "$state_dir/current") == "$RELEASE_TAG" ]]
            compose stop "${app_services[@]}"
            result=0
            database_backup "$path" || result=$?
            start_release
            exit "$result"
            ;;
        restore) database_restore "$path" ;;
        *) echo "Unknown database command" >&2; exit 2 ;;
    esac
fi
