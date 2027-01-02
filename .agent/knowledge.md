# Cabinet knowledge map

| Area | Source and validation |
| --- | --- |
| Standalone webhook and delivery | [Webhook](../cabinet_app/webhook.py), [service](../cabinet_app/service.py), [pairing](../cabinet_app/pairing.py), [medical state](../cabinet_app/medical.py), and [Meta adapter](../whatsapp.py). Legacy tests are in `cabinet_app/`. |
| Standalone dashboard | [Dashboard API and access checks](../cabinet_app/dashboard.py), [clinic domain operations](../cabinet_app/cabinet.py), [browser UI](../cabinet_app/clinic_ui/), and [public simulation](../cabinet_app/public_demo.py). New standalone tests live in `tests/standalone/`. |
| Cloud deployment | [Webhook, publisher, worker](../cloud/api.py), [private dashboard](../cloud/dashboard.py), [pipeline](../cloud/pipeline.py), [PostgreSQL adapter](../cloud/db.py), and [Terraform](../infra/). The [disposable PostgreSQL harness](../scripts/check_postgres.py) runs `cloud.integration`. Add focused tests in `tests/cloud/`. |
| AI | [Shared AI package](../cabinet_app/ai/) and [provider tests](../tests/ai/). Verify decision prerequisites and downstream delivery behavior separately. Keep provider tests synthetic and network-free. |
| Image packaging | [Standalone Dockerfile](../cabinet_app/Dockerfile), [cloud Dockerfile](../cloud/Dockerfile), and their adjacent `Dockerfile.dockerignore` files. Both image contexts must include `cabinet_app/ai/*.py` because both deployments import the package. |
| CI and delivery | [Verification workflow](../.github/workflows/ci.yml), [OCI workflow](../.github/workflows/oci-deploy.yml), [dashboard tunnel workflow](../.github/workflows/oci-dashboard-tunnel.yml), and [deployment contracts](../tests/ops/). Check the branch-sensitive job conditions in YAML. |

## Context retrieval

Start with `git ls-files`, `rg`, or `git grep`. Use `python -m tools.code_index build --limit 5` for the tracked Python inventory and `python -m tools.code_index context "<capability or symbol>" --limit 5` for implementation and test leads. Confirm results in source. Use targeted reads and keep indexes local. The latest handoff is [here](handoff.md). If the workspace has a more recent local handoff under `.agents/context/`, check its claims against Git and CI.

## Validation

Use the [engineering guide](../docs/engineering-platform.md#local-validation) and mirror the applicable [CI steps](../.github/workflows/ci.yml). Current CI floors are 78.79% standalone and 84.17% cloud. The cloud percentage combines the PostgreSQL integration run and the cloud suite in one coverage data file. Keep the two deployment coverage files separate.

For packaging changes, build both affected images with the repository root as context and run the [offline smoke script](../scripts/smoke.py) in each image. The [container regression script](../scripts/regress-container.sh) uses disposable containers and volumes. It checks more than a module import, including HTTP behavior and restart persistence.

For live release work, consult [CI/CD](../docs/ci-cd.md), [deployment](../docs/deployment.md), and [rollback](../docs/rollback.md). Treat old run numbers, endpoints, branches, and dependency versions as historical until reverified.
