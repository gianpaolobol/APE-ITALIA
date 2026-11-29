#!/usr/bin/env bash
# Restores a backup produced by deploy/backup.sh into the staging stack (destructive for current data).
# Usage: deploy/restore.sh <backup-dir> <stamp> --yes
set -euo pipefail
DIR="${1:?backup directory required}"; STAMP="${2:?backup stamp required}"
[ "${3:-}" = "--yes" ] || { echo "Refusing to restore without --yes (this replaces current data)"; exit 2; }
# Reject incomplete/misdirected backups before any Docker operation. The backup directory
# must be private and immutable to other writers throughout validation and restore.
[[ "$STAMP" =~ ^[0-9]{8}T[0-9]{6}Z$ ]] || { echo "Invalid backup stamp" >&2; exit 2; }
manifest="SHA256SUMS-$STAMP"
dump="db-$STAMP.dump"
evidence="evidence-$STAMP.tar"
(
  cd -- "$DIR"
  for file in "$manifest" "$dump" "$evidence"; do
    [[ -f "$file" && ! -L "$file" && -s "$file" ]] || { echo "Missing or invalid backup member" >&2; exit 2; }
  done
  mapfile -t entries < "$manifest"
  [[ ${#entries[@]} -eq 2 ]] || { echo "Invalid backup manifest" >&2; exit 2; }
  # backup.sh writes exactly these two records, in this order, with two spaces.
  [[ ${entries[0]:0:66} =~ ^[[:xdigit:]]{64}\ \ $ && ${entries[1]:0:66} =~ ^[[:xdigit:]]{64}\ \ $ ]] || { echo "Invalid backup manifest" >&2; exit 2; }
  # Check exact filenames, not regex patterns.
  [[ ${entries[0]:66} == "$dump" && ${entries[1]:66} == "$evidence" ]] || { echo "Invalid backup manifest" >&2; exit 2; }
  sha256sum --strict -c "$manifest"
)
COMPOSE=(docker compose -f "$(dirname "$0")/docker-compose.staging.yml" --env-file "$(dirname "$0")/.env")
# Fail closed before stopping containers or changing data.
"${COMPOSE[@]}" config --format json 2>/dev/null | python3 "$(dirname "$0")/../scripts/verify-staging-isolation.py" >&2
"${COMPOSE[@]}" stop api worker web
"${COMPOSE[@]}" exec -T postgres pg_restore -U ape -d ape_italia --clean --if-exists --no-owner < "$DIR/db-$STAMP.dump"
"${COMPOSE[@]}" run --rm --no-deps -T --entrypoint sh api -c 'rm -rf /var/lib/ape-italia/evidence/* && tar -C /var/lib/ape-italia -xf -' < "$DIR/evidence-$STAMP.tar"
"${COMPOSE[@]}" up -d api worker web
