#!/bin/sh
# Bootstrap the first Compose snapshot while retaining the original Quadlets.
set -eu
umask 077
SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
. "$SCRIPT_DIR/oci-common.sh"
ROOT=${1:?deployment root}
iid=${2:?workflow run number}
image=${3:?candidate image}
valid_root "$ROOT" && valid_image "$image" || exit 2
case "$iid" in ''|*[!0-9]*) exit 2 ;; esac
[ "${OCI_SCHEMA_COMPATIBLE:-}" = true ]
state="$ROOT/state"
mkdir -p "$state/snapshots"
exec 9>"$state/deploy.lock"
flock -n 9
[ ! -e "$state/current" ] || {
    echo '::error title=OCI cutover::A Compose baseline already exists'
    exit 1
}
[ -s "$ROOT/checks.conf" ] || {
    echo '::error title=OCI cutover::The live health-check configuration is missing'
    exit 1
}
quadlets() {
    systemctl --user "$@" cabinet-demo.service cabinet-doctor.service
}
verify_quadlets() {
    for unit in cabinet-demo.service cabinet-doctor.service; do
        systemctl --user is-active --quiet "$unit" || return 1
    done
    sh "$SCRIPT_DIR/smoke-test.sh" "$ROOT/checks.conf" 8791
}
verify_quadlets || {
    echo '::error title=OCI cutover::The existing Quadlets failed baseline checks'
    exit 1
}
for container in cabinet-demo cabinet-doctor; do
    original=$(podman inspect --format '{{.Image}}' "$container")
    podman image inspect "$original" >/dev/null
done
podman pull "$image" >/dev/null
[ "$(podman image inspect --format '{{.Digest}}' "$image")" = "${image##*@}" ]
snap=$(mktemp -d "$state/snapshots/cutover.XXXXXXXX")
printf '%s\n' "$image" > "$snap/image"
printf '%s\n' "$iid" > "$snap/iid"
printf '%s\n' compatible > "$snap/schema-state"
cp "$ROOT/compose.env" "$snap/compose.env"
cp "$SCRIPT_DIR/docker-compose.production.yml" "$snap/docker-compose.production.yml"
compose "$snap" config --quiet
[ -z "$(compose "$snap" ps -a -q)" ] || {
    echo '::error title=OCI cutover::The Compose project already contains containers'
    exit 1
}

compose_attempted=false
restore_quadlets() {
    rc=$?
    trap - EXIT
    trap '' HUP INT TERM
    if [ -f "$state/current" ] && [ "$(cat "$state/current")" = "$snap" ]; then
        exit "$rc"
    fi
    if [ "$compose_attempted" = true ]; then
        compose "$snap" down || echo '::error title=OCI rollback::Could not remove candidate containers'
    fi
    if quadlets unmask && quadlets start && verify_quadlets; then
        echo 'Quadlet rollback verified'
    else
        echo '::error title=OCI rollback::Quadlet restoration or verification failed'
    fi
    exit "$rc"
}
trap restore_quadlets EXIT
trap 'exit 1' HUP INT TERM
quadlets mask --now
for unit in cabinet-demo.service cabinet-doctor.service; do
    load=$(systemctl --user show --property=LoadState --value "$unit")
    active=$(systemctl --user show --property=ActiveState --value "$unit")
    pid=$(systemctl --user show --property=MainPID --value "$unit")
    result=$(systemctl --user show --property=Result --value "$unit")
    status=$(systemctl --user show --property=ExecMainStatus --value "$unit")
    container=${unit%.service}
    running=$(podman ps --filter "name=^${container}$" --format '{{.Names}}')
    # Quadlet can report Podman's SIGTERM exit as a failed systemd state after removal.
    if [ "$load" != masked ] || [ "$pid" != 0 ] || [ -n "$running" ] ||
        { [ "$active" != inactive ] &&
            { [ "$active" != failed ] || [ "$result" != exit-code ] || [ "$status" != 143 ]; }; }; then
        echo "::error title=OCI cutover::Quadlet did not shut down safely ($unit, load=$load, active=$active, result=$result, exit=$status)"
        exit 1
    fi
done
compose_attempted=true
apply_snapshot "$snap" || {
    echo '::error title=OCI cutover::Candidate Compose startup or verification failed'
    exit 1
}
printf '%s\n' "$snap" > "$state/current.tmp"
mv "$state/current.tmp" "$state/current"
trap - EXIT HUP INT TERM
echo 'First Cabinet Compose deployment verified and adopted'
