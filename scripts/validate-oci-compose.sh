#!/bin/sh
set -eu
umask 077
SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
. "$SCRIPT_DIR/oci-common.sh"
ROOT=${1:?deployment root}
CABINET_IMAGE=${2:?candidate image}
valid_root "$ROOT" && valid_image "$CABINET_IMAGE"
[ ! -f "$ROOT/state/current" ] || exit 0
config=$(mktemp "$ROOT/.compose-env.XXXXXXXX")
trap 'rm -f "$config"' EXIT
python3 - >"$config" 2>/dev/null <<'PY' || {
import os
import re
import subprocess
from pathlib import Path

for unit, key in (
    ("cabinet-demo.service", "CABINET_ENV_FILE"),
    ("cabinet-doctor.service", "CABINET_DASHBOARD_ENV_FILE"),
):
    source = subprocess.check_output(
        ["systemctl", "--user", "show", unit, "--property=SourcePath", "--value"],
        text=True,
    ).strip()
    references = re.findall(
        r"^\s*EnvironmentFile=(.+)$", Path(source).read_text(), re.MULTILINE
    )
    if len(references) != 1:
        raise ValueError("Expected one EnvironmentFile reference")
    path = Path(references[0].strip().replace("%h", str(Path.home()))).resolve(strict=True)
    metadata = path.stat()
    if not re.fullmatch(r"/[A-Za-z0-9_./-]+", str(path)):
        raise ValueError("Unsupported environment-file path")
    if not path.is_file() or metadata.st_uid != os.getuid() or metadata.st_mode & 0o077:
        raise ValueError("Environment file must be private and owned by the deployment user")
    print(f"{key}={path}")
print("CABINET_DATA_VOLUME=cabinet-data")
print("CABINET_WEBHOOK_PORT=18879")
print("CABINET_DASHBOARD_PORT=18881")
PY
    echo '::error title=OCI Compose::Could not validate private Quadlet environment-file references'
    exit 1
}
export CABINET_IMAGE
if ! oci_compose --project-name cabinet-production --env-file "$config" \
    -f "$SCRIPT_DIR/docker-compose.production.yml" config --quiet >/dev/null 2>&1; then
    echo '::error title=OCI Compose::Compose rejected the candidate configuration with the live environment files'
    exit 1
fi
if [ -e "$ROOT/compose.env" ]; then
    cmp -s "$config" "$ROOT/compose.env" || {
        echo '::error title=OCI Compose::Existing compose.env differs from the verified Quadlet configuration'
        exit 1
    }
else
    ln "$config" "$ROOT/compose.env"
fi
echo 'Candidate Compose configuration validated with both live environment files'
