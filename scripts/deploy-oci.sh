#!/bin/sh
set -eu
umask 077
SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
. "$SCRIPT_DIR/oci-common.sh"
mode=${1:?mode}
ROOT=${2:?deployment root}
valid_root "$ROOT" || exit 2
export ROOT SCRIPT_DIR
iid=${3:?pipeline IID}
echo "$iid" | grep -Eq '^[0-9]+$' || exit 2
mkdir -p "$ROOT/state/snapshots"
exec 9>"$ROOT/state/deploy.lock"
flock -n 9 || { echo "Cabinet deployment locked"; exit 1; }
state="$ROOT/state"
[ -f "$state/current" ] || {
    echo "Cabinet Compose baseline is not adopted; inspect and approve migration before deployment"
    exit 1
}
current="$(cat "$state/current")"
case "$current" in "$state"/snapshots/*) ;; *) exit 2 ;; esac
[ -f "$current/image" ] && [ -f "$current/iid" ]
last="$(cat "$current/iid")"
case "$last" in *[!0-9]*|'') exit 2 ;; esac
if [ "$mode" = verify ]; then
    [ "$iid" = "$last" ] || { echo "Deployment superseded"; exit 1; }
    if verify_snapshot "$current"; then exit 0; fi
    echo "Verification failed; attempting application rollback"
    sh "$SCRIPT_DIR/rollback-oci.sh" "$ROOT" "$iid" locked
    exit 1
fi
[ "$mode" = deploy ] || exit 2
image=${4:?immutable image}
valid_image "$image" || exit 2
[ "$iid" -ge "$last" ] || { echo "Older pipeline rejected"; exit 1; }
[ "${OCI_SCHEMA_COMPATIBLE:-}" = true ] || {
    echo "Schema compatibility approval required"; exit 1;
}
verify_snapshot "$current" || { echo "Current baseline is unhealthy"; exit 1; }
if [ "$iid" = "$last" ]; then
    [ "$(cat "$current/image")" = "$image" ] || { echo "Pipeline image conflict"; exit 1; }
    echo "Cabinet deployment already verified"
    exit 0
fi
for tool in podman flock curl df; do command -v "$tool" >/dev/null; done
podman compose version >/dev/null
[ "$(uname -m)" = x86_64 ] || { echo "Unsupported host architecture"; exit 1; }
available="$(df -Pk "$ROOT" | awk 'NR==2 {print $4}')"
[ "$available" -ge "${OCI_MIN_FREE_KB:-2097152}" ] || { echo "Insufficient disk"; exit 1; }
# Host registry credentials must already be installed in the deployment user's auth store.
podman pull "$image" >/dev/null
actual="$(podman image inspect --format '{{.Digest}}' "$image")"
[ "$actual" = "${image##*@}" ] || { echo "Digest mismatch"; exit 1; }
next="$(mktemp -d "$state/snapshots/release.XXXXXXXX")"
printf '%s\n' "$image" > "$next/image"
printf '%s\n' "$iid" > "$next/iid"
date -u '+%Y-%m-%dT%H:%M:%SZ' > "$next/timestamp"
printf '%s\n' compatible > "$next/schema-state"
cp "$ROOT/compose.env" "$next/compose.env"
cp "$SCRIPT_DIR/docker-compose.production.yml" "$next/docker-compose.production.yml"
compose "$next" config --quiet
# The previous snapshot remains intact until verification succeeds.
if ! apply_snapshot "$next"; then
    echo "Deployment failed; restoring previous application"
    if apply_snapshot "$current"; then echo "Rollback verified"; else echo "Rollback failed; operator intervention required"; fi
    exit 1
fi
printf '%s\n' "$current" > "$state/previous.tmp"
mv "$state/previous.tmp" "$state/previous"
printf '%s\n' "$next" > "$state/current.tmp"
mv "$state/current.tmp" "$state/current"
echo "Cabinet deployment verified"
