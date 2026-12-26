# OCI Cabinet deployment

## Host prerequisites

The existing deployment record describes rootless Podman Quadlets on an x86-64 VM. Current live topology requires inspection. The pipeline uses rootless Podman Compose and creates no cloud resources. It never changes networking or restarts PIOLET.

Install Podman with a compatible Compose provider, `flock`, `curl` and SSH. Use a dedicated rootless account with a read-only registry token in its Podman auth store. Keep application credentials in a private mode-0600 file. Docker daemon access can be root-equivalent. Confirm volume ownership for UID 10001, disk and memory headroom, and compatible schema changes.

The deployment directory requires a non-secret `compose.env` with absolute paths and approved values.

```dotenv
CABINET_ENV_FILE=/absolute/private/path/to/cabinet.env
CABINET_DASHBOARD_ENV_FILE=/absolute/private/path/to/dashboard.env
CABINET_DATA_VOLUME=existing-cabinet-volume
CABINET_WEBHOOK_PORT=approved-loopback-port
CABINET_DASHBOARD_PORT=approved-loopback-port
```

Ports must be numeric. The named volume is external and is never removed by the pipeline. The private environment file uses the keys in [the example](../cabinet_app/.env.example).

Use `cabinet-data` with host loopback ports `18879` and `18881` for the existing webhook and doctor services. Set the environment file paths from those services' Quadlet definitions on the host. The dashboard defaults to the webhook environment file when `CABINET_DASHBOARD_ENV_FILE` is unset. Preserve the separately configured public demo on port `18882` and its isolated `cabinet-public-data` volume during this cutover.

Create `checks.conf` in the deployment directory with four reviewed URLs, one per line with a final newline. They must be read-only endpoints without credentials or query strings. Expected responses are webhook without token 403, private dashboard 200, proxy webhook route without token 403 and PIOLET health 200. For the documented OCI PIOLET endpoint `http://127.0.0.1:18878/webhook`, the check instead requires an active `piolet-demo.service` and the expected unauthenticated response of 403.

## Initial migration

Run the protected GitHub Actions workflow with operation `cutover`. Supply the existing webhook tunnel URL ending in `/webhook` and the existing PIOLET health URL if the host lacks `checks.conf`. The workflow verifies SQLite backup restoration and validates the live environment-file references, current health and candidate Compose configuration before stopping the webhook and doctor Quadlets.

The cutover masks those two Quadlets, starts the digest-pinned Compose services and records the baseline only after verification. On failure it removes the candidate Compose containers, unmasks and starts the original Quadlets, and verifies their health. The public demo and both tunnels keep running throughout. For a host already running Compose without a baseline, use the separate `adopt` operation.

## Routine deployment

GitHub Actions uploads the revision's scripts over verified SSH. The host lock serializes Cabinet operations. The script rejects stale workflow run numbers, verifies the baseline, checks disk and architecture, pulls the digest and validates Compose. It replaces only Cabinet's webhook and dashboard, checks image IDs, restart counts, read-only SQLite access and the four endpoints. A failed check restores the previous snapshot. The default disk reserve is 2 GiB.

No zero-downtime guarantee is made. Shared proxy or PIOLET changes require separate owner approval.
