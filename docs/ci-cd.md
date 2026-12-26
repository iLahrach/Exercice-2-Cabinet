# GitHub Actions OCI delivery

The [OCI workflow](../.github/workflows/oci-deploy.yml) is the only deployment path. It runs the reusable [verification workflow](../.github/workflows/ci.yml), builds the standalone image once, tests the image in isolation, scans its saved archive and publishes the same image to GHCR. The deployment receives the registry digest. The separate GCP release workflow remains unchanged.

Pushes to main and the initial ci/github-oci-deployment branch run verification and enter the protected OCI environment. Pull requests cannot deploy. GitHub environment protection must be configured by the repository owner. The deployment script also requires explicit enablement and schema compatibility.

## GitHub configuration

Create the environment `cabinet-oci-production` with required reviewers and allowed deployment branches. Allow the initial deployment branch only for the approved rollout. Remove it from the workflow and environment rules after migration to main.

Set these environment secrets.

| Secret | Purpose |
| --- | --- |
| OCI_HOST | Approved VM address |
| OCI_SSH_USER | Dedicated rootless deployment account |
| OCI_SSH_PRIVATE_KEY | Deployment SSH private key |
| OCI_SSH_KNOWN_HOSTS | Independently verified SSH host key entry |

Set these environment variables.

| Variable | Purpose |
| --- | --- |
| OCI_SSH_PORT | SSH port, defaults to 22 |
| OCI_DEPLOY_PATH | Absolute Cabinet-specific deployment directory |
| OCI_DEPLOY_ENABLED | Set to true only when the owner enables live deployment |
| OCI_SCHEMA_COMPATIBLE | Set to true after reviewing the release and backup plan |

GitHub's token needs package write permission for publishing. The new GHCR package path is `ghcr.io/OWNER/REPOSITORY/cabinet-oci`. Check its visibility and access settings. The VM uses a separately provisioned read-only GHCR token in the deployment user's Podman authentication store. WhatsApp credentials remain in the private VM environment file.

## Activation

1. Configure the protected environment, secrets and variables. Verify the SSH host key through an independent trusted channel.
2. Confirm the VM prerequisites and backup plan in [deployment](deployment.md).
3. Run the inspect operation from the workflow on the default branch once the workflow is merged. Review the actual topology and resource capacity.
4. Complete an owner-approved migration to the Cabinet Compose project through a reviewed GitHub Actions change if the host still uses Quadlets. This workflow deliberately refuses to stop unknown services.
5. Adopt the verified running Compose baseline using the protected maintenance operation and its immutable image reference.
6. Enable deployment and approve the deployment job. Review the image digest and verification result. Retain the previous image and snapshot.

GitHub only exposes workflow dispatch once the workflow exists on the default branch. Initial branch pushes can run the push workflow. Missing environment configuration or an unadopted baseline causes deployment to fail closed.

## Quality gates

Source tests retain the standalone and cloud coverage floors. PostgreSQL tests use a disposable local cluster. The production container checks verify the filesystem, non-root user, HTTP behavior, restart and SQLite persistence without networking. Trivy rejects HIGH and CRITICAL findings and detected secrets. Gitleaks and dependency audits run in the reusable workflow. Investigate findings before changing policy.

The image uses a pinned base digest and a hash-locked Linux amd64 dependency set. Refresh the lock in the matching base image when dependencies change. Keep the deployed and previous validated digests available in GHCR.

## Local validation

Run the commands in the [engineering guide](engineering-platform.md#local-validation), plus the following on Linux.

```sh
python -m unittest discover -s tests/ops -q
for s in scripts/*oci*.sh scripts/smoke-test.sh scripts/regress-container.sh; do sh -n "$s"; done
docker build --platform linux/amd64 -f cabinet_app/Dockerfile -t cabinet-ci:local .
export CANDIDATE_IMAGE="$(docker image inspect cabinet-ci:local --format '{{.Id}}')"
sh scripts/regress-container.sh
```

The workflow template and digest promotion can be reused for PIOLET. Keep application configuration, tests, locks and deployment credentials separate.
