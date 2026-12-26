#!/bin/sh
set -eu
SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
. "$SCRIPT_DIR/oci-common.sh"
# Each line is a reviewed URL. Never source this file as shell code.
file=${1:?checks file required}
dashboard_port=${2:-18791}
[ "$(wc -l < "$file" | tr -d ' ')" -eq 4 ]
webhook="$(sed -n '1p' "$file")"
dashboard="$(sed -n '2p' "$file")"
proxy="$(sed -n '3p' "$file")"
peer="$(sed -n '4p' "$file")"
check_url "$webhook" 403
check_url "$dashboard" 200 --header "Host: 127.0.0.1:$dashboard_port"
check_url "$proxy" 403
if [ "$peer" = http://127.0.0.1:18878/webhook ]; then
    systemctl --user is-active --quiet piolet-demo.service
    check_url "$peer" 403
else
    check_url "$peer" 200
fi
