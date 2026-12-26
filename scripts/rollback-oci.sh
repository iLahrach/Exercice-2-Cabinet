#!/bin/sh
set -eu
umask 077
SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
. "$SCRIPT_DIR/oci-common.sh"
ROOT=${1:?deployment root}
iid=${2:?expected pipeline IID}
valid_root "$ROOT" || exit 2
echo "$iid" | grep -Eq '^[0-9]+$' || exit 2
export ROOT SCRIPT_DIR
mode=${3:-rollback}
case "$mode" in rollback|locked|--check) ;; *) exit 2 ;; esac
if [ "$mode" != locked ]; then
    exec 9>"$ROOT/state/deploy.lock"
    flock -n 9 || exit 1
fi
state="$ROOT/state"
current="$(cat "$state/current")"
[ "$(cat "$current/iid")" = "$iid" ] || { echo "Deployment superseded"; exit 1; }
previous="$(cat "$state/previous")"
case "$previous" in "$state"/snapshots/*) ;; *) exit 2 ;; esac
if [ "$mode" = --check ]; then
    image=$(cat "$previous/image")
    valid_image "$image"
    [ "$(podman image inspect --format '{{.Digest}}' "$image")" = "${image##*@}" ]
    compose "$previous" config --quiet
    verify_snapshot "$current"
    echo "Rollback target verified and current Cabinet release healthy"
    exit 0
fi
# Preserve the high-water mark after rollback to reject older pipelines.
restored="$(mktemp -d "$state/snapshots/restore.XXXXXXXX")"
cp "$previous/image" "$previous/compose.env" "$previous/docker-compose.production.yml" \
    "$previous/schema-state" "$restored/"
printf '%s\n' "$iid" > "$restored/iid"
date -u '+%Y-%m-%dT%H:%M:%SZ' > "$restored/timestamp"
podman pull "$(cat "$restored/image")" >/dev/null
if ! apply_snapshot "$restored"; then
    echo "Rollback failed; operator intervention required"
    exit 1
fi
printf '%s\n' "$restored" > "$state/current.tmp"
mv "$state/current.tmp" "$state/current"
rm "$state/previous"
echo "Cabinet rollback verified"
