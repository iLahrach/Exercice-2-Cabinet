#!/bin/sh
set -eu
umask 077
config_dir="$HOME/.config/cabinet-ngrok"
unit_dir="$HOME/.config/containers/systemd"
unit=cabinet-dashboard-tunnel
endpoint=https://drainable-nemesis-hug.ngrok-free.dev
image=docker.io/ngrok/ngrok:alpine
proxy_image=docker.io/nginxinc/nginx-unprivileged:alpine
proxy=cabinet-dashboard-tunnel-proxy
IFS= read -r token
IFS= read -r allowed_email
IFS= read -r assistant_email
case "$token" in ''|*[!a-zA-Z0-9_-]*) exit 2 ;; esac
mkdir -p "$config_dir" "$unit_dir"
chmod 700 "$config_dir"
curl -fsS --max-time 8 -o /dev/null -H 'Host: 127.0.0.1:18791' http://127.0.0.1:18881/
podman pull "$image" >/dev/null
image=$(podman image inspect "$image" --format '{{index .RepoDigests 0}}')
case "$image" in *'@sha256:'*) ;; *) exit 2 ;; esac
podman pull "$proxy_image" >/dev/null
proxy_image=$(podman image inspect "$proxy_image" --format '{{index .RepoDigests 0}}')
case "$proxy_image" in *'@sha256:'*) ;; *) exit 2 ;; esac

python3 - "$endpoint" "$allowed_email" "$assistant_email" "$config_dir" <<'PY'
import json
import re
import secrets
import sys
from pathlib import Path

url, doctor, assistant, directory = sys.argv[1:]
accounts = {"doctor": doctor, **({"assistant": assistant} if assistant else {})}
if len(set(accounts.values())) != len(accounts) or any(
    not re.fullmatch(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9.-]+", email)
    for email in accounts.values()
):
    raise SystemExit("Invalid or duplicate Google account")
identity = "actions.ngrok.oauth.identity.email"
deny_unknown = " && ".join(f"{identity} != {json.dumps(email)}" for email in accounts.values())
keys = {role: secrets.token_hex(32) for role in ("doctor", "assistant")}
request_rules = [
    {"actions": [{"type": "oauth", "config": {"provider": "google"}}]},
    {
        "expressions": [deny_unknown],
        "actions": [{"type": "deny"}],
    },
]
for role, email in accounts.items():
    request_rules.append({
        "expressions": [f"{identity} == {json.dumps(email)}"],
        "actions": [{
            "type": "add-headers",
            "config": {"headers": {"x-cabinet-google-access": keys[role]}},
        }],
    })
path = Path(directory)
(path / "google-access.json").write_text(json.dumps(keys))
(path / "ngrok.yml").write_text(json.dumps({
    "version": "3",
    "agent": {"web_addr": "false", "update_check": False},
    "endpoints": [{
        "name": "cabinet",
        "url": url,
        "upstream": {"url": "http://127.0.0.1:18883"},
        "traffic_policy": {"on_http_request": request_rules},
    }],
}))
PY
printf 'NGROK_AUTHTOKEN=%s\n' "$token" > "$config_dir/agent.env"
unset token
podman run --rm --network none --user 0 --cap-drop=ALL \
    --volume "$config_dir/ngrok.yml:/etc/ngrok.yml:ro,Z" "$image" \
    config check --config /etc/ngrok.yml
cat > "$config_dir/proxy.conf" <<'EOF'
pid /tmp/nginx.pid;
error_log stderr crit;
events {}
http {
    access_log off;
    map_hash_bucket_size 128;
    client_body_temp_path /tmp/client-body;
    proxy_temp_path /tmp/proxy;
    fastcgi_temp_path /tmp/fastcgi;
    uwsgi_temp_path /tmp/uwsgi;
    scgi_temp_path /tmp/scgi;
    client_max_body_size 5500000;
    map "$request_method:$http_origin" $reject_origin {
        default 0;
        "POST:https://drainable-nemesis-hug.ngrok-free.dev" 0;
        ~^POST: 1;
    }
    server {
        listen 127.0.0.1:18883;
        location / {
            if ($reject_origin) { return 403; }
            proxy_set_header Host 127.0.0.1:18791;
            proxy_set_header Origin http://127.0.0.1:18791;
            proxy_pass http://127.0.0.1:18881;
        }
    }
}
EOF
# The image's non-root user must be able to read this non-secret file.
chmod 644 "$config_dir/proxy.conf"
podman run --rm --network none --cap-drop=ALL \
    --volume "$config_dir/proxy.conf:/etc/nginx/nginx.conf:ro,Z" "$proxy_image" nginx -t
cat > "$unit_dir/$proxy.container" <<EOF
[Unit]
Description=Cabinet dashboard loopback proxy

[Container]
Image=$proxy_image
ContainerName=$proxy
Network=host
Volume=$config_dir/proxy.conf:/etc/nginx/nginx.conf:ro,Z
DropCapability=ALL
NoNewPrivileges=true

[Service]
Restart=always
RestartSec=10
EOF
cat > "$unit_dir/$unit.container" <<EOF
[Unit]
Description=Authenticated Cabinet dashboard ngrok tunnel
Requires=$proxy.service
After=$proxy.service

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
systemctl --user restart "$proxy.service"
curl -fsS --retry 5 --retry-connrefused --retry-delay 1 --max-time 8 -o /dev/null http://127.0.0.1:18883/
status=$(curl -sS -o /dev/null -w '%{http_code}' --max-time 8 -X POST \
    -H 'Origin: https://untrusted.invalid' http://127.0.0.1:18883/api/live)
[ "$status" = 403 ]
systemctl --user restart "$unit.service"
trap 'systemctl --user stop "$unit.service"' EXIT
for attempt in $(seq 1 15); do
    response=$(curl --silent --max-time 8 --output /dev/null \
        --header 'ngrok-skip-browser-warning: 1' \
        --write-out '%{http_code} %{redirect_url}' "$endpoint/") || response=
    case "$response" in
        '302 https://accounts.google.com/'*|'302 https://idp.ngrok.com/'*)
            systemctl --user is-active --quiet "$unit.service"
            dashboard=$(podman ps -q --filter label=com.docker.compose.project=cabinet-production \
                --filter label=com.docker.compose.service=dashboard)
            [ -n "$dashboard" ]
            podman exec -i "$dashboard" python -c '
import os
import sys
import tempfile
from pathlib import Path
from cabinet_app.dashboard import ROOT
with tempfile.NamedTemporaryFile(dir=ROOT, delete=False) as config:
    config.write(sys.stdin.buffer.read())
os.replace(config.name, Path(ROOT) / "google-access.json")
' < "$config_dir/google-access.json"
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
