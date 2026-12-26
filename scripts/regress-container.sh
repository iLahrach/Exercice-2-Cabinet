#!/bin/sh
set -eu
: "${CANDIDATE_IMAGE:?}"
if { [ "${CI:-}" != true ] || [ "${ALLOW_LOCAL_IMAGE_ID:-}" = true ]; } && echo "$CANDIDATE_IMAGE" | grep -Eq '^sha256:[a-f0-9]{64}$'; then
    : # Local validation may use the immutable local configuration ID.
else
    echo "$CANDIDATE_IMAGE" | grep -Eq '^.+@sha256:[a-f0-9]{64}$'
fi
name="cabinet-test-${CI_JOB_ID:-local}-$$"
volume="$name-data"
cleanup() {
    status=$?
    if [ "$status" -ne 0 ]; then
        # Application logs can contain payloads. Emit only state and exit codes.
        for container in "$name" "$name-ui"; do
            docker inspect --format '{{.Name}} {{.State.Status}} {{.State.ExitCode}}' "$container" 2>/dev/null || :
            for marker in 'Application startup failed' 'Traceback' 'Webhook signature rejected' 'Cabinet ignored: line mismatch'; do
                count="$(docker logs "$container" 2>&1 | grep -F -c "$marker" || :)"
                printf '%s: %s occurrences\n' "$marker" "$count"
            done
        done
    fi
    docker rm -f "$name-ui" "$name" >/dev/null 2>&1 || :
    docker volume rm "$volume" >/dev/null 2>&1 || :
    if [ "$status" -eq 0 ]; then
        printf '<testsuite name="container" tests="1"><testcase name="production-image"/></testsuite>\n' > container-results.xml
    else
        printf '<testsuite name="container" tests="1" failures="1"><testcase name="production-image"><failure message="Container regression failed"/></testcase></testsuite>\n' > container-results.xml
    fi
    exit "$status"
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
docker run --rm -i --network none "$CANDIDATE_IMAGE" python - < scripts/check_image.py
docker run --rm -i --network none "$CANDIDATE_IMAGE" python - local < scripts/smoke.py
docker volume create "$volume" >/dev/null
docker run -d --name "$name" --network none -v "$volume:/data" \
    -e META_APP_SECRET=fixture -e VERIFY_TOKEN=challenge \
    -e WHATSAPP_PHONE_NUMBER_ID=10001 "$CANDIDATE_IMAGE" >/dev/null
docker run -d --name "$name-ui" --network none -v "$volume:/data" \
    "$CANDIDATE_IMAGE" uvicorn cabinet_app.dashboard:app --host 127.0.0.1 --port 18791 --no-access-log >/dev/null
wait_ready() {
    count=0
    until docker exec "$1" python -c "import socket; socket.create_connection(('127.0.0.1',$2),2).close()" >/dev/null 2>&1; do
        count=$((count + 1))
        [ "$count" -lt 30 ] || return 1
        sleep 2
    done
}
wait_ready "$name" 8080
wait_ready "$name-ui" 18791
docker exec -i "$name" python - webhook < scripts/blackbox.py
docker exec -i "$name-ui" python - dashboard < scripts/blackbox.py
docker exec "$name" python -c "import sqlite3; c=sqlite3.connect('/data/dispatch.db'); assert c.execute(\"SELECT name FROM sqlite_master WHERE name='events'\").fetchone()"
docker restart "$name" >/dev/null
wait_ready "$name" 8080
docker exec -i "$name" python - webhook < scripts/blackbox.py
docker exec "$name" python -c "import sqlite3; c=sqlite3.connect('/data/dispatch.db'); assert c.execute(\"SELECT name FROM sqlite_master WHERE name='events'\").fetchone()"
test "$(docker inspect --format '{{.State.Health.Status}}' "$name")" != unhealthy
