#!/usr/bin/env bash
source "$(dirname -- "${BASH_SOURCE[0]}")/database.sh"

target=${1:?Usage: deploy.sh COMMIT_SHA}
set_release "$target"
prepare_state
bash "$infra_dir/production/check-environment.sh" "$target"
if [[ ${FINRESOLVE_SKIP_PULL:-false} != true ]]; then
    compose pull
fi

previous=""
if [[ -f $state_dir/current ]]; then
    previous=$(cat "$state_dir/current")
    set_release "$previous"
    compose stop "${app_services[@]}"
    backup="$state_dir/backups/$(date -u +'%Y%m%dT%H%M%SZ')-$previous"
    if ! database_backup "$backup"; then
        echo "Backup failed. Resuming the previous release." >&2
        start_release
        exit 1
    fi
elif [[ -n $(docker ps -aq --filter "label=com.docker.compose.project=$project") ||
        -n $(docker volume ls -q --filter "label=com.docker.compose.project=$project") ]]; then
    echo "Existing project has no recorded release. Verify its schema and establish release state first." >&2
    exit 1
fi

set_release "$target"
if start_release; then
    if [[ -n $previous && $previous != "$target" ]]; then
        printf '%s\n' "$previous" > "$state_dir/previous.tmp"
        mv -f -- "$state_dir/previous.tmp" "$state_dir/previous"
    fi
    record_release "$target"
    echo "Deployed $target"
    exit 0
fi

echo "Release failed its startup or smoke checks. Stopping application processes." >&2
compose stop "${app_services[@]}"
if [[ -n $previous ]]; then
    set_release "$previous"
    if schema_is_compatible && start_release; then
        echo "Restored previous release $previous"
    else
        compose stop "${app_services[@]}"
        echo "Automatic rollback unavailable. Backups are at $backup." >&2
    fi
fi
exit 1
