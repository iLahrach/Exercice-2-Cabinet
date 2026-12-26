#!/bin/sh
# Shared helpers for the application-specific rootless Podman deployment.
set -eu
valid_image() {
    echo "$1" | grep -Eq '^[a-zA-Z0-9._:/-]+@sha256:[a-f0-9]{64}$'
}
valid_root() {
    echo "$1" | grep -Eq '^/[a-zA-Z0-9_/-]+$' && [ "$1" != / ]
}
lock_deployment() {
    # The old file can still be held by containers started before fd 9 was closed.
    exec 9>"$ROOT/state/operation.lock"
    flock -n 9 || { echo "Cabinet deployment locked"; return 1; }
}
oci_compose() (
    if [ -x "$ROOT/tools/compose-1.5.0/bin/podman-compose" ]; then
        export PODMAN_COMPOSE_PROVIDER="$ROOT/tools/compose-1.5.0/bin/podman-compose"
    fi
    podman compose "$@" 9>&-
)
compose() (
    snapshot=$1
    shift
    CABINET_IMAGE="$(sed -n '1p' "$snapshot/image")"
    valid_image "$CABINET_IMAGE"
    export CABINET_IMAGE
    oci_compose --project-name cabinet-production --env-file "$snapshot/compose.env" \
        -f "$snapshot/docker-compose.production.yml" "$@"
)
check_url() (
    url=$1
    expected=$2
    shift 2
    echo "$url" | grep -Eq '^https?://[a-zA-Z0-9.:-]+(/[a-zA-Z0-9/_-]*)?$'
    count=0
    while [ "$count" -lt 20 ]; do
        code="$(curl --silent --output /dev/null --max-time 5 --write-out '%{http_code}' "$@" "$url" || :)"
        [ "$code" = "$expected" ] && return 0
        count=$((count + 1))
        sleep 2
    done
    return 1
)
verify_snapshot() (
    snap=$1
    image="$(sed -n '1p' "$snap/image")"
    valid_image "$image" || return 1
    expected="$(podman image inspect --format '{{.Id}}' "$image")" || return 1
    for service in webhook dashboard; do
        id="$(podman ps --quiet --no-trunc \
            --filter label=com.docker.compose.project=cabinet-production \
            --filter "label=com.docker.compose.service=$service")" || return 1
        case "$id" in ''|*[!a-f0-9]*) return 1 ;; esac
        actual="$(podman inspect --format '{{.Image}}' "$id")" || return 1
        [ "${actual#sha256:}" = "${expected#sha256:}" ] || return 1
        [ "$(podman inspect --format '{{.State.Running}}' "$id")" = true ] || return 1
        [ "$(podman inspect --format '{{.RestartCount}}' "$id")" -lt 3 ] || return 1
        podman exec "$id" python -c "import sqlite3; c=sqlite3.connect('file:/data/dispatch.db?mode=ro',uri=True); assert c.execute(\"SELECT name FROM sqlite_master WHERE name='events'\").fetchone()" >/dev/null || return 1
    done
    sh "$SCRIPT_DIR/smoke-test.sh" "$ROOT/checks.conf"
)
apply_snapshot() (
    snap=$1
    compose "$snap" config --quiet || return 1
    compose "$snap" up -d --no-deps webhook dashboard || return 1
    count=0
    until verify_snapshot "$snap"; do
        count=$((count + 1))
        [ "$count" -lt 3 ] || return 1
        sleep 3
    done
)
