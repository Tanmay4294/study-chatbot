#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
envfile=${ENV_FILE:-.env.prod}
dc=(docker compose --env-file "$envfile" -f docker-compose.prod.yml)
remote=${BACKUP_REMOTE:-$(sed -n 's/^BACKUP_REMOTE=//p' "$envfile" | tail -1)}
: "${remote:?Configure BACKUP_REMOTE}"
stamp=${1:-$(date -u +%F)}
[[ $stamp =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]]
tmp=$(mktemp -d)
scratch="restore_check_$(date +%s)_$$"
cleanup() {
    "${dc[@]}" exec -T db sh -ec 'dropdb --if-exists -U "$POSTGRES_USER" "$1"' sh "$scratch"
    rm -rf "$tmp"
}
trap cleanup EXIT
rclone copy "$remote/daily/$stamp" "$tmp"
(cd "$tmp" && sha256sum -c SHA256SUMS)
"${dc[@]}" exec -T db sh -ec 'createdb -U "$POSTGRES_USER" "$1"' sh "$scratch"
"${dc[@]}" exec -T db sh -ec 'pg_restore --exit-on-error -U "$POSTGRES_USER" -d "$1"' sh "$scratch" < "$tmp/database.dump"
mkdir "$tmp/files"
tar -xzf "$tmp/files.tar.gz" -C "$tmp/files" --no-same-owner
"${dc[@]}" exec -T db sh -ec 'psql -v ON_ERROR_STOP=1 -At -U "$POSTGRES_USER" -d "$1" -c "select count(*) from users"' sh "$scratch"
"${dc[@]}" exec -T db sh -ec 'psql -v ON_ERROR_STOP=1 -At -U "$POSTGRES_USER" -d "$1" -c "select sha256,storage_path from document_versions v join documents d on d.id=v.document_id where d.deleted_at is null"' sh "$scratch" > "$tmp/sources"
while IFS='|' read -r sha path; do
    [[ $path == /data/files/* ]]
    echo "$sha  $tmp/files/${path#/data/files/}" | sha256sum -c -
done < "$tmp/sources"
