# Cabinet engineering platform

This phase uses the validated local PIOLET branch `refactor/architecture-and-ai-context` at `8bce205b6ee16998a0487b925c7b0302793ef386`. Cabinet's starting revision was `81855fdc05a9d188ab53b00aced8cbc5e31170ee`.

## Reuse decisions

| Classification | PIOLET component | Cabinet decision |
| --- | --- | --- |
| Reused unchanged | Context retrieval skill, tooling package entry files and query engine | Imported the original files with bounded metadata, dependency, reference and test queries. |
| Adapted through configuration | Ruff and mypy settings, quality dependency pins, branch coverage | Kept Python 3.13 and the upstream lint rules. Ruff checks the repository's Python code, mypy covers runtime packages and the index, and each deployment has a measured coverage floor. |
| Adapted through configuration | Git-based privacy filter and cache handling | Kept the tracked Python and ignore-rule boundaries. Added Cabinet operational-data and credential exclusions and ignored the generated cache. |
| Adapted through configuration | CI and developer workflow | Added a pinned quality group, offline checks, dependency consistency and reporting to Cabinet’s existing verify workflow. Kept the existing PostgreSQL, JavaScript, Terraform and image checks on their established paths. |
| Adapted through small implementation changes | Index collection, cache and CLI | Added narrow typing and stream compatibility fixes so the imported tooling passes the type gate. Kept the existing CLI, index format and query ranking. |
| Adapted through small implementation changes | `AGENTS.md`, architecture, bug, feature and test skills | Mapped the workflows to Cabinet entry points, documentation, privacy rules and current test layout. Wrote a fresh repository map from Cabinet. |
| Adapted through small implementation changes | Static architecture check and index tests | Reused AST-based import inspection for Cabinet's deployment boundary. Adapted the index tests to neutral synthetic source and added a forced-tracked privacy regression. |
| Adapted through small implementation changes | Benchmark methodology | Used the same evidence-first comparison, byte accounting and timing approach with Cabinet entry points and repeated warm trials. [Results and method](context-benchmark.md) |
| Excluded | PIOLET application and deployment policy | Excluded business rules, application fixtures, configuration and credentials, index artifacts and handoff history. Cabinet uses its own layer rules, cycle exceptions, coverage floors and release workflows. |

## Local validation

Run from the repository root with a Python 3.13 virtual environment, a pip version that supports dependency groups, Node.js, and the PostgreSQL binaries. Use PostgreSQL 16 to match the reference environment. The harness uses a disposable password-protected loopback cluster and mocks external adapters.

```sh
python -m pip install --group quality -r cabinet_app/requirements.txt -r cloud/requirements.txt
python -m pip check
python -m ruff format --check --output-format concise
python -m ruff check --output-format concise
python -m ruff check --select C901 --exit-zero --output-format concise cabinet_app cloud whatsapp.py
python -m mypy
python -m unittest discover -s tests/unit -q
python -W error:::fastapi.testclient -m coverage run -m unittest discover -s cabinet_app -t . -q
python -m coverage report -m --fail-under=78.79
node --check cabinet_app/clinic_ui/ui.js
python scripts/check_postgres.py "$(pg_config --bindir)" --coverage
python -m coverage report --data-file=.coverage.cloud -m --fail-under=84.17
```

On Windows, pass the full PostgreSQL bin path in place of the shell substitution. The cloud suite includes three adapter contracts for task requests, storage integrity and scheduler errors. To run just those contracts without PostgreSQL, use `python -m unittest -q cloud.integration.Transport`.

The branch-inclusive floors use measured baselines. Standalone counts the standalone package and the shared WhatsApp gateway. Cloud counts its own production package in a separate report. Test modules are excluded, and both reports include unexecuted production code in their scope.

Run the security checks with Gitleaks 8.30.0 and the pinned dependency scanner. The history scan uses redaction. The staged scan covers changes before they enter history. The audits resolve both deployments independently, including transitive dependencies, and query public advisory data.

```sh
gitleaks git --no-banner --redact=100 --log-opts="--all --diff-merges=first-parent --no-textconv --no-ext-diff" .
gitleaks git --staged --no-banner --redact=100 .
python -m pip install --group security
python -m pip_audit --progress-spinner off -r cabinet_app/requirements.txt
python -m pip_audit --progress-spinner off -r cabinet_app/requirements.txt -r cloud/requirements.txt
```

The [technical guide](technique.md#recette-reproductible-sans-déploiement) has the Terraform 1.13.5 and Docker build and network-isolated smoke commands. Validation runs on pull requests, pushes to main and manual dispatch. Manual publish and promotion workflows reuse the tested images from the same verification run. Package and provider downloads and advisory queries can require network access.

## Architecture review

The static import test checks standalone independence and prevents runtime imports of tests and developer tooling. It checks new `domain`, `application`, `infrastructure` and `delivery` modules within either deployment, and maps existing modules with known responsibilities. Legacy application imports of SQLite, PostgreSQL, transport and the WhatsApp gateway have exact exceptions. The pairing and service cycle has two exact edge exceptions. Remove each exception when removing its dependency. The check covers static imports, including function-local imports. Dynamic imports and new mixed-responsibility modules require review.

Use Ruff's advisory complexity report and the index's branch counts to guide review. Compare local and cloud entry points for duplicated decisions and check their transaction and retry behavior before consolidating them. For example, both dashboards encode which reports can be rejected, while the standalone route checks after a read and the cloud route uses a conditional update with `RETURNING`. Both deployments already share document receipt and delivery rules in `cabinet_app.medical`. See the [repository map](../.agents/context/repository-map.md) and [index commands](context-retrieval.md).
