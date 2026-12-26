#!/bin/sh
# Run only after an owner-approved migration to the Compose project.
set -eu
umask 077
SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
. "$SCRIPT_DIR/oci-common.sh"
ROOT=${1:?deployment root}
image=${2:?existing validated digest}
valid_root "$ROOT" && valid_image "$image" || exit 2
export ROOT SCRIPT_DIR
mkdir -p "$ROOT/state/snapshots"
exec 9>"$ROOT/state/deploy.lock"
flock -n 9 || exit 1
[ ! -e "$ROOT/state/current" ] || { echo "Already adopted"; exit 1; }
snap="$(mktemp -d "$ROOT/state/snapshots/adopt.XXXXXXXX")"
printf '%s\n' "$image" > "$snap/image"
printf '0\n' > "$snap/iid"
date -u '+%Y-%m-%dT%H:%M:%SZ' > "$snap/timestamp"
printf '%s\n' compatible > "$snap/schema-state"
cp "$ROOT/compose.env" "$snap/compose.env"
compose_file="$SCRIPT_DIR/docker-compose.production.yml"
[ -f "$compose_file" ] || compose_file="$SCRIPT_DIR/../docker-compose.production.yml"
cp "$compose_file" "$snap/docker-compose.production.yml"
verify_snapshot "$snap"
printf '%s\n' "$snap" > "$ROOT/state/current"
echo "Existing Cabinet Compose deployment adopted"
