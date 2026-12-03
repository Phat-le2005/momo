#!/usr/bin/env bash
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"

prepare_state
current=$(cat "$state_dir/current")
target=${1:-$(cat "$state_dir/previous")}
set_release "$target"
compose pull --policy missing api commerce-api web commerce-web worker monitor-worker commerce-worker
compose stop "${app_services[@]}"

if schema_is_compatible && start_release; then
    record_release "$target"
    printf '%s\n' "$current" > "$state_dir/previous"
    echo "Rolled back to $target"
else
    set_release "$current"
    if schema_is_compatible; then
        start_release || compose stop "${app_services[@]}"
    fi
    echo "Rollback did not pass the schema or smoke checks. Check the backup before cutover." >&2
    exit 1
fi
