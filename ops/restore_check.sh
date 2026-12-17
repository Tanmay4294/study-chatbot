#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
envfile=${ENV_FILE:-.env.prod}
dc=(docker compose --env-file "$envfile" -f docker-compose.prod.yml)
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
stamp=${1:-}
if [[ -n $stamp && ! $stamp =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]]; then
    echo "Usage: bash ops/restore_check.sh [YYYY-MM-DD]" >&2
    exit 2
fi
tmp=$(mktemp -d)
scratch="restore_check_$(date +%s)_$$"
cleanup() {
    "${dc[@]}" exec -T db sh -ec 'dropdb --if-exists -U "$POSTGRES_USER" "$1"' sh "$scratch" || true
    rm -rf "$tmp"
}
trap cleanup EXIT
snapshot=$(restic snapshots --json | python3 -c '
import json, sys
wanted = sys.argv[1] if len(sys.argv) > 1 else ""
tag = "workspace-" + wanted if wanted else ""
rows = []
for row in json.load(sys.stdin):
    tags = row.get("tags") or []
    if wanted and tag not in tags:
        continue
    if not wanted and not any(item.startswith("workspace-") for item in tags):
        continue
    rows.append(row)
rows.sort(key=lambda row: row.get("time", ""))
print(rows[-1]["id"] if rows else "")
' "$stamp")
[[ -n $snapshot ]] || { echo "No matching encrypted backup snapshot found." >&2; exit 1; }
restic restore "$snapshot" --target "$tmp/restore"
sum_file=$(find "$tmp/restore" -name SHA256SUMS -type f -print -quit)
[[ -n $sum_file ]]
stage=$(dirname "$sum_file")
(cd "$stage" && sha256sum -c SHA256SUMS)
"${dc[@]}" exec -T db sh -ec 'createdb -U "$POSTGRES_USER" "$1"' sh "$scratch"
"${dc[@]}" exec -T db sh -ec 'pg_restore --exit-on-error -U "$POSTGRES_USER" -d "$1"' sh "$scratch" < "$stage/database.dump"
mkdir "$tmp/files"
tar -xzf "$stage/files.tar.gz" -C "$tmp/files" --no-same-owner
"${dc[@]}" exec -T db sh -ec 'psql -v ON_ERROR_STOP=1 -At -U "$POSTGRES_USER" -d "$1" -c "select count(*) from users"' sh "$scratch"
"${dc[@]}" exec -T db sh -ec 'psql -v ON_ERROR_STOP=1 -At -U "$POSTGRES_USER" -d "$1" -c "select sha256,storage_path from document_versions v join documents d on d.id=v.document_id where d.deleted_at is null"' sh "$scratch" > "$tmp/sources"
while IFS='|' read -r sha path; do
    [[ $path == /data/files/* ]]
    echo "$sha  $tmp/files/${path#/data/files/}" | sha256sum -c -
done < "$tmp/sources"
