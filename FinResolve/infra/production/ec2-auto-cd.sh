#!/usr/bin/env bash
# GitOps Auto-CD poller for EC2: watches origin/integration/finresolve-three-hosts
# and builds + deploys new commits locally without relying on GitHub Actions minutes.
set -Eeuo pipefail
umask 077

repo_dir=${FINRESOLVE_REPO_DIR:-/opt/momo}
branch=${FINRESOLVE_CD_BRANCH:-integration/finresolve-three-hosts}
state_dir=${FINRESOLVE_STATE_DIR:-/var/lib/finresolve-deploy}
env_file=${FINRESOLVE_ENV_FILE:-/etc/finresolve/production.env}
force_deploy=false
if [[ ${1:-} == "--force" ]]; then
  force_deploy=true
fi

install -d -m 700 "$state_dir"
exec 8>"$state_dir/auto-cd.lock"
if ! flock -n 8; then
  echo "[auto-cd] Another deploy is already running; skipping."
  exit 0
fi

if [[ ! -d "$repo_dir/.git" ]]; then
  echo "[auto-cd] Repository not found at $repo_dir" >&2
  exit 1
fi
if [[ ! -r "$env_file" ]]; then
  echo "[auto-cd] Missing $env_file; run setup-ec2-accounts.sh first." >&2
  exit 1
fi

cd "$repo_dir"
git config --global --add safe.directory "$repo_dir" 2>/dev/null || true

# Use root-readable git credentials if configured (mode 600).
git_extra=()
if [[ -r /etc/finresolve/git-credentials ]]; then
  git_extra=(-c "credential.helper=store --file=/etc/finresolve/git-credentials")
fi

git "${git_extra[@]}" fetch origin "$branch" --quiet
remote_sha=$(git rev-parse FETCH_HEAD)
current_sha=$(cat "$state_dir/current" 2>/dev/null || true)
last_failed_sha=$(cat "$state_dir/last-failed" 2>/dev/null || true)

if [[ $force_deploy != true ]]; then
  if [[ "$remote_sha" == "$current_sha" ]]; then
    exit 0
  fi
  if [[ "$remote_sha" == "$last_failed_sha" ]]; then
    echo "[auto-cd] Commit $remote_sha previously failed; waiting for a newer commit or --force."
    exit 0
  fi
fi

echo "[auto-cd] Deploying $branch @ $remote_sha (previous: ${current_sha:-none})"
(
  # Docker preserves checkout modes when copying source for non-root app users.
  umask 022
  git switch --detach "$remote_sha" --quiet
)

if ! bash FinResolve/infra/production/check-environment.sh "$remote_sha"; then
  printf '%s\n' "$remote_sha" > "$state_dir/last-failed"
  exit 1
fi

if ! bash -c '
  source FinResolve/infra/production/common.sh
  set_release "$1"
  compose pull db commerce-db
  compose build api commerce-api web commerce-web
' _ "$remote_sha"; then
  printf '%s\n' "$remote_sha" > "$state_dir/last-failed"
  exit 1
fi

if [[ -f /etc/nginx/sites-available/finresolve ]]; then
  install -m 644 FinResolve/infra/nginx-production-proxy.conf /etc/nginx/snippets/finresolve-proxy.conf
  install -m 644 FinResolve/infra/nginx-production.conf /etc/nginx/sites-available/finresolve
  nginx -t
  systemctl reload nginx
fi

if ! FINRESOLVE_SKIP_PULL=true bash FinResolve/infra/production/deploy.sh "$remote_sha"; then
  printf '%s\n' "$remote_sha" > "$state_dir/last-failed"
  exit 1
fi

rm -f "$state_dir/last-failed"
bash -c '
  source FinResolve/infra/production/common.sh
  set_release "$(cat "$state_dir/current")"
  compose exec -T api python -m app.product_operations.cli install MERCHANT_FINSHOP_01 CSESS_FINSHOP_DEFAULT_01 1 || true
'
echo "[auto-cd] Successfully deployed $remote_sha"
