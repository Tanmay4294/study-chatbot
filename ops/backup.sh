#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
envfile=${ENV_FILE:-.env.prod}
dc=(docker compose --env-file "$envfile" -f docker-compose.prod.yml)
# Read the remote as a literal value, without executing shell in the env file.
remote=${BACKUP_REMOTE:-$(sed -n 's/^BACKUP_REMOTE=//p' "$envfile" | tail -1)}
: "${remote:?Configure BACKUP_REMOTE}"
if [[ -z ${RESTIC_PASSWORD:-} && -z ${RESTIC_PASSWORD_FILE:-} ]]; then
    echo "Set RESTIC_PASSWORD or RESTIC_PASSWORD_FILE for encrypted backups." >&2
    exit 1
fi
case "$remote" in
    /*|./*|../*|~*) repo=$remote ;;
    rclone:*) repo=$remote ;;
    *) repo="rclone:$remote" ;;
esac
export RESTIC_REPOSITORY="$repo"
stamp=$(date -u +%F)
host=$(hostname)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
stage="$tmp/stage"
mkdir -p "$stage"
# Hold a session lock while taking both snapshots. Library transactions that
# publish or unlink source blobs share the other side of this lock.
coproc GUARD { "${dc[@]}" exec -T db sh -ec 'psql -X -qAt -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"'; }
guard_pid=$GUARD_PID
printf '%s\n' "select pg_advisory_lock(9081701);" "select 'locked';" >&"${GUARD[1]}"
while IFS= read -r line <&"${GUARD[0]}"; do [[ $line == locked ]] && break; done
[[ ${line:-} == locked ]]
"${dc[@]}" exec -T db sh -ec 'pg_dump -Fc -U "$POSTGRES_USER" "$POSTGRES_DB"' > "$stage/database.dump"
"${dc[@]}" exec -T api tar -czf - -C /data/files . > "$stage/files.tar.gz"
printf '%s\n' '\q' >&"${GUARD[1]}"
wait "$guard_pid"
(cd "$stage" && sha256sum database.dump files.tar.gz > SHA256SUMS)
if ! restic snapshots >/dev/null 2>&1; then
    restic init
fi
# Restic deduplicates and encrypts snapshots. Each run is incremental.
restic backup "$stage" --host "$host" --tag "workspace-$stamp"
restic forget --host "$host" --keep-daily 7 --keep-weekly 4 --prune
