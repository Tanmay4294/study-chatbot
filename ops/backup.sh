#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
envfile=${ENV_FILE:-.env.prod}
dc=(docker compose --env-file "$envfile" -f docker-compose.prod.yml)
# Read the remote as a literal value, without executing shell in the env file.
remote=${BACKUP_REMOTE:-$(sed -n 's/^BACKUP_REMOTE=//p' "$envfile" | tail -1)}
: "${remote:?Configure BACKUP_REMOTE}"
stamp=$(date -u +%F)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
# Hold a session lock while taking both snapshots. Library transactions that
# publish or unlink source blobs share the other side of this lock.
coproc GUARD { "${dc[@]}" exec -T db sh -ec 'psql -X -qAt -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"'; }
guard_pid=$GUARD_PID
printf '%s\n' "select pg_advisory_lock(9081701);" "select 'locked';" >&"${GUARD[1]}"
while IFS= read -r line <&"${GUARD[0]}"; do [[ $line == locked ]] && break; done
[[ ${line:-} == locked ]]
"${dc[@]}" exec -T db sh -ec 'pg_dump -Fc -U "$POSTGRES_USER" "$POSTGRES_DB"' > "$tmp/database.dump"
"${dc[@]}" exec -T api tar -czf - -C /data/files . > "$tmp/files.tar.gz"
printf '%s\n' '\q' >&"${GUARD[1]}"
wait "$guard_pid"
(cd "$tmp" && sha256sum database.dump files.tar.gz > SHA256SUMS)
publish() {
    local prefix=$1 keep=$2
    local dest="$remote/$prefix/$stamp"
    if ! rclone lsf "$remote/$prefix" --dirs-only | grep -Fxq "$stamp/"; then
        rclone copy "$tmp" "$dest" --exclude SHA256SUMS
        rclone copyto "$tmp/SHA256SUMS" "$dest/SHA256SUMS"
    elif ! rclone cat "$dest/SHA256SUMS" > /dev/null; then
        rclone copy "$tmp" "$dest" --exclude SHA256SUMS
        rclone copyto "$tmp/SHA256SUMS" "$dest/SHA256SUMS"
    fi
    mapfile -t dated < <(rclone lsf "$remote/$prefix" --dirs-only | grep -E '^[0-9]{4}-[0-9]{2}-[0-9]{2}/$' | sort -r)
    for day in "${dated[@]:keep}"; do rclone purge "$remote/$prefix/$day"; done
}
publish daily 7
if [[ $(date -u +%u) == 7 ]]; then publish weekly 4; fi
