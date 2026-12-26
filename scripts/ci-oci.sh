#!/bin/sh
# GitHub Actions transport. All host changes run through the versioned bundle.
set -eu
mode=${1:?mode}
: "${OCI_HOST:?}" "${OCI_SSH_USER:?}" "${OCI_DEPLOY_PATH:?}" "${GITHUB_SHA:?}" "${OCI_DEPLOY_RUN:?}"
: "${OCI_SSH_KEY_FILE:?}" "${OCI_KNOWN_HOSTS_FILE:?}"
[ "${OCI_DEPLOY_ENABLED:-}" = true ] || { echo "OCI deployment is disabled"; exit 1; }
port=${OCI_SSH_PORT:-22}
echo "$OCI_HOST" | grep -Eq '^[a-zA-Z0-9.-]+$'
echo "$OCI_SSH_USER" | grep -Eq '^[a-zA-Z0-9_-]+$'
echo "$OCI_DEPLOY_PATH" | grep -Eq '^/[a-zA-Z0-9_/-]+$'
[ "$OCI_DEPLOY_PATH" != / ]
echo "$port" | grep -Eq '^[0-9]+$'
echo "$GITHUB_SHA" | grep -Eq '^[a-f0-9]{40}$'
echo "$OCI_DEPLOY_RUN" | grep -Eq '^[0-9]+$'
target="$OCI_SSH_USER@$OCI_HOST"
remote="$OCI_DEPLOY_PATH/releases/$GITHUB_SHA"
run_transport() {
    errors="$(mktemp)"
    if "$@" 2>"$errors"; then
        rm -f "$errors"
        return 0
    else
        status=$?
    fi
    reason="SSH or remote command failed"
    if grep -qi 'REMOTE HOST IDENTIFICATION HAS CHANGED' "$errors"; then
        reason="SSH host key changed"
    elif grep -qi 'Host key verification failed\|No .* host key is known' "$errors"; then
        reason="SSH host key verification failed"
    elif grep -qi 'Permission denied (publickey' "$errors"; then
        reason="SSH public-key authentication rejected"
    elif grep -qi 'Load key\|UNPROTECTED PRIVATE KEY\|invalid format' "$errors"; then
        reason="SSH private key could not be loaded"
    elif grep -qi 'Permission denied\|Read-only file system' "$errors"; then
        reason="Filesystem permission denied"
    elif grep -qi 'No such file or directory' "$errors"; then
        reason="Required file or directory missing"
    elif grep -qi 'Could not resolve hostname' "$errors"; then
        reason="SSH hostname resolution failed"
    elif grep -qi 'Connection timed out\|Operation timed out' "$errors"; then
        reason="SSH connection timed out"
    elif grep -qi 'Connection refused' "$errors"; then
        reason="SSH connection refused"
    fi
    rm -f "$errors"
    echo "::error title=OCI transport::$reason (stage ${transport_stage:-unknown}, exit $status)"
    return "$status"
}
ssh_run() {
    run_transport ssh -i "$OCI_SSH_KEY_FILE" -p "$port" -o BatchMode=yes -o StrictHostKeyChecking=yes \
        -o "UserKnownHostsFile=$OCI_KNOWN_HOSTS_FILE" -o ConnectTimeout=10 "$target" "$@"
}
case "$mode" in
    deploy|cutover)
        [ "${OCI_SCHEMA_COMPATIBLE:-}" = true ] || { echo "Schema approval required"; exit 1; }
        image="$(sed -n 's/^image=//p' release.txt)"
        echo "$image" | grep -Eq '^[a-zA-Z0-9._:/-]+@sha256:[a-f0-9]{64}$'
        ;;
    adopt)
        image=${OCI_BASELINE_IMAGE:?validated baseline digest required}
        echo "$image" | grep -Eq '^[a-zA-Z0-9._:/-]+@sha256:[a-f0-9]{64}$'
        ;;
    inspect)
        transport_stage=remote-inspect
        ssh_run "sh -s -- '$OCI_DEPLOY_PATH'" <<'REMOTE'
root=$1
printf 'Architecture: '; uname -m
for file in state/current compose.env checks.conf; do
    if [ -f "$root/$file" ]; then echo "$file: present"; else echo "$file: missing"; fi
done
for unit in cabinet-demo.service cabinet-tunnel.service cabinet-public-demo.service cabinet-public-tunnel.service cabinet-doctor.service; do
    status=$(systemctl --user is-active "$unit" 2>/dev/null || :)
    printf '%s: %s\n' "$unit" "${status:-unknown}"
done
for tool in podman flock curl; do
    if command -v "$tool" >/dev/null 2>&1; then echo "$tool: available"; else echo "$tool: missing"; fi
done
if podman compose version >/dev/null 2>&1; then echo 'Podman Compose: available'; else echo 'Podman Compose: unavailable'; fi
if command -v podman >/dev/null 2>&1; then
    podman ps -a --filter name=cabinet --format '{{.Names}}' | while IFS= read -r container; do
        case "$container" in *[!a-zA-Z0-9_.-]*|'') continue ;; esac
        printf 'Container: %s\n' "$container"
        podman inspect --format '  state={{.State.Status}} image_id={{.Image}} ports={{.NetworkSettings.Ports}}' "$container" || :
        podman inspect --format '{{range .Mounts}}  mount type={{.Type}} name={{.Name}} destination={{.Destination}}{{println}}{{end}}' "$container" || :
    done
fi
REMOTE
        ssh_run "python3 - '$OCI_DEPLOY_PATH'" < scripts/inspect-oci-migration.py
        exit 0
        ;;
    backup-check)
        transport_stage=remote-backup-check
        ssh_run "podman unshare python3 - '$OCI_DEPLOY_PATH'" < scripts/verify-oci-backup.py
        exit 0
        ;;
    prepare-compose)
        transport_stage=remote-prepare-compose
        ssh_run "sh -s -- '$OCI_DEPLOY_PATH'" <<'REMOTE'
set -eu
umask 077
provider="$1/tools/compose-1.5.0/bin/podman-compose"
if [ -x "$provider" ]; then
    export PODMAN_COMPOSE_PROVIDER="$provider"
fi
if ! podman compose version >/dev/null 2>&1; then
    environment="$1/tools/compose-1.5.0"
    if ! python3 -m venv "$environment" >/dev/null 2>&1 ||
        ! "$environment/bin/python" -m pip --isolated install --disable-pip-version-check --only-binary=:all: --no-deps \
            'podman-compose==1.5.0' 'python-dotenv==1.1.1' 'PyYAML==6.0.2' >/dev/null 2>&1 ||
        ! "$environment/bin/python" -m pip check >/dev/null 2>&1; then
        echo '::error title=OCI Compose::Rootless provider setup failed during venv creation, package installation, or dependency validation'
        exit 1
    fi
    export PODMAN_COMPOSE_PROVIDER="$provider"
fi
podman compose version >/dev/null 2>&1 || {
    echo '::error title=OCI Compose::Podman could not invoke the selected Compose provider'
    exit 1
}
echo 'Podman Compose provider verified under the deployment account'
REMOTE
        transport_stage=remote-current-health
        ssh_run "sh -s -- '$OCI_DEPLOY_PATH'" <<'REMOTE'
set -eu
[ ! -f "$1/state/current" ] || exit 0
for unit in cabinet-demo.service cabinet-doctor.service cabinet-tunnel.service cabinet-public-demo.service cabinet-public-tunnel.service; do
    systemctl --user is-active --quiet "$unit" || {
        echo "::error title=OCI health::Current Cabinet service is inactive ($unit)"
        exit 1
    }
done
webhook_status=$(curl --silent --output /dev/null --max-time 10 --write-out '%{http_code}' http://127.0.0.1:18879/webhook)
dashboard_status=$(curl --silent --output /dev/null --max-time 10 --write-out '%{http_code}' \
    --header 'Host: 127.0.0.1:8791' http://127.0.0.1:18881/)
[ "$webhook_status" = 403 ] && [ "$dashboard_status" = 200 ] || {
    echo "::error title=OCI health::Unexpected loopback status (webhook=$webhook_status dashboard=$dashboard_status)"
    exit 1
}
echo 'Current Cabinet Quadlets and loopback endpoints verified'
REMOTE
        exit 0
        ;;
    verify|rollback|rollback-check) ;;
    *) exit 2 ;;
esac
transport_stage=prepare-release-directory
ssh_run "mkdir -p '$remote'"
transport_stage=upload-release-bundle
run_transport scp -i "$OCI_SSH_KEY_FILE" -P "$port" -o BatchMode=yes -o StrictHostKeyChecking=yes \
    -o "UserKnownHostsFile=$OCI_KNOWN_HOSTS_FILE" \
    scripts/deploy-oci.sh scripts/rollback-oci.sh scripts/adopt-oci.sh scripts/oci-common.sh \
    scripts/smoke-test.sh scripts/validate-oci-compose.sh scripts/cutover-oci.sh \
    docker-compose.production.yml "$target:$remote/"
transport_stage=remote-$mode
case "$mode" in
    deploy)
        transport_stage=remote-compose-config
        ssh_run "sh '$remote/validate-oci-compose.sh' '$OCI_DEPLOY_PATH' '$image'"
        transport_stage=remote-deploy
        ssh_run "OCI_SCHEMA_COMPATIBLE=true sh '$remote/deploy-oci.sh' deploy '$OCI_DEPLOY_PATH' '$OCI_DEPLOY_RUN' '$image'"
        ssh_run "sh '$remote/deploy-oci.sh' verify '$OCI_DEPLOY_PATH' '$OCI_DEPLOY_RUN'"
        ;;
    cutover)
        transport_stage=remote-compose-config
        ssh_run "sh '$remote/validate-oci-compose.sh' '$OCI_DEPLOY_PATH' '$image'"
        if [ -n "${OCI_WEBHOOK_HEALTH_URL:-}${OCI_PIOLET_HEALTH_URL:-}" ]; then
            for url in "${OCI_WEBHOOK_HEALTH_URL:-}" "${OCI_PIOLET_HEALTH_URL:-}"; do
                if ! printf '%s\n' "$url" | grep -Eq '^https?://[A-Za-z0-9.:-]+(/[A-Za-z0-9/_-]*)?$' ||
                    [ "$(printf '%s\n' "$url" | wc -l)" -ne 1 ]; then
                    echo '::error title=OCI cutover::Provide both health URLs without credentials or query strings'
                    exit 1
                fi
            done
            transport_stage=remote-health-config
            printf '%s\n' http://127.0.0.1:18879/webhook http://127.0.0.1:18881/ \
                "$OCI_WEBHOOK_HEALTH_URL" "$OCI_PIOLET_HEALTH_URL" |
                ssh_run "umask 077; set -C; if [ -f '$OCI_DEPLOY_PATH/checks.conf' ]; then cmp -s - '$OCI_DEPLOY_PATH/checks.conf'; else cat > '$OCI_DEPLOY_PATH/checks.conf'; fi"
        fi
        transport_stage=remote-cutover
        ssh_run "OCI_SCHEMA_COMPATIBLE=true sh '$remote/cutover-oci.sh' '$OCI_DEPLOY_PATH' '$OCI_DEPLOY_RUN' '$image'"
        ;;
    verify) ssh_run "sh '$remote/deploy-oci.sh' verify '$OCI_DEPLOY_PATH' '$OCI_DEPLOY_RUN'" ;;
    rollback) ssh_run "sh '$remote/rollback-oci.sh' '$OCI_DEPLOY_PATH' '$OCI_DEPLOY_RUN'" ;;
    rollback-check) ssh_run "sh '$remote/rollback-oci.sh' '$OCI_DEPLOY_PATH' '$OCI_DEPLOY_RUN' --check" ;;
    adopt) ssh_run "sh '$remote/adopt-oci.sh' '$OCI_DEPLOY_PATH' '$image'" ;;
esac
