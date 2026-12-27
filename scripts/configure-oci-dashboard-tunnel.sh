#!/bin/sh
set -eu
umask 077
config_dir="$HOME/.config/cabinet-ngrok"
unit_dir="$HOME/.config/containers/systemd"
unit=cabinet-dashboard-tunnel
endpoint=https://drainable-nemesis-hug.ngrok-free.dev
image=docker.io/ngrok/ngrok:alpine
IFS= read -r token
IFS= read -r allowed_email
case "$token" in ''|*[!a-zA-Z0-9_-]*) exit 2 ;; esac
mkdir -p "$config_dir" "$unit_dir"
chmod 700 "$config_dir"
curl -fsS --max-time 8 -o /dev/null -H 'Host: 127.0.0.1:18791' http://127.0.0.1:18881/
podman pull "$image" >/dev/null
image=$(podman image inspect "$image" --format '{{index .RepoDigests 0}}')
case "$image" in *'@sha256:'*) ;; *) exit 2 ;; esac

python3 - "$endpoint" "$allowed_email" > "$config_dir/ngrok.yml" <<'PY'
import json
import re
import sys

url, email = sys.argv[1:]
if not re.fullmatch(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9.-]+", email):
    raise SystemExit("Invalid allowed email")
request_rules = [
    {"actions": [{"type": "oauth", "config": {"provider": "google"}}]},
    {
        "expressions": [f"actions.ngrok.oauth.identity.email != {json.dumps(email)}"],
        "actions": [{"type": "deny"}],
    },
    {
        "expressions": [
            f"req.method == 'POST' && (!('origin' in req.headers) || "
            f"req.headers['origin'] != [{json.dumps(url)}])"
        ],
        "actions": [{"type": "deny"}],
    },
    {
        "expressions": ["req.method == 'POST'"],
        "actions": [
            {"type": "remove-headers", "config": {"headers": ["origin"]}},
            {"type": "add-headers", "config": {"headers": {"origin": "http://127.0.0.1:18791"}}},
        ],
    },
    {"actions": [{"type": "add-headers", "config": {"headers": {"host": "127.0.0.1:18791"}}}]},
]
print(json.dumps({
    "version": "3",
    "agent": {"web_addr": "false", "update_check": False},
    "endpoints": [{
        "name": "cabinet",
        "url": url,
        "upstream": {"url": "http://127.0.0.1:18881"},
        "traffic_policy": {"on_http_request": request_rules},
    }],
}))
PY
printf 'NGROK_AUTHTOKEN=%s\n' "$token" > "$config_dir/agent.env"
unset token
podman run --rm --network none --user 0 --cap-drop=ALL \
    --volume "$config_dir/ngrok.yml:/etc/ngrok.yml:ro,Z" "$image" \
    config check --config /etc/ngrok.yml
cat > "$unit_dir/$unit.container" <<EOF
[Unit]
Description=Authenticated Cabinet dashboard ngrok tunnel

[Container]
Image=$image
ContainerName=$unit
Network=host
User=0
EnvironmentFile=$config_dir/agent.env
Volume=$config_dir/ngrok.yml:/etc/ngrok.yml:ro,Z
DropCapability=ALL
NoNewPrivileges=true
Exec=start --config /etc/ngrok.yml cabinet

[Service]
Restart=always
RestartSec=10

[Install]
WantedBy=default.target
EOF
systemctl --user daemon-reload
systemctl --user restart "$unit.service"
trap 'systemctl --user stop "$unit.service"' EXIT
for attempt in $(seq 1 15); do
    response=$(curl --silent --max-time 8 --output /dev/null \
        --header 'ngrok-skip-browser-warning: 1' \
        --write-out '%{http_code} %{redirect_url}' "$endpoint/") || response=
    case "$response" in
        '302 https://accounts.google.com/'*|'302 https://idp.ngrok.com/'*)
            systemctl --user is-active --quiet "$unit.service"
            trap - EXIT
            echo 'Anonymous access redirected to the identity provider'
            exit 0
            ;;
        '200 '*)
            echo '::error::Anonymous access returned HTTP 200'
            exit 1
            ;;
    esac
    sleep 4
done
echo '::error::Could not verify a Google sign-in redirect'
exit 1
