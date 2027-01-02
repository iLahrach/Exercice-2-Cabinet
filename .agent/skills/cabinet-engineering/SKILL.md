---
name: cabinet-engineering
description: Implement and validate Cabinet changes or diagnose failing tests, Docker builds, and GitHub Actions jobs. Use for Cabinet application code, architecture reviews, test development, and deployment workflow maintenance.
---

# Cabinet engineering

1. Read [constraints](../../constraints.md) and the relevant part of the [knowledge map](../../knowledge.md). Inspect the working tree, branch, HEAD, and applicable instructions. Read [handoff](../../handoff.md) as historical evidence and check volatile details against the current branch.
2. Locate the affected contract with tracked paths, a targeted search, and the relevant tests. For a failure, capture the exact failing job, step, assertion, or command. Reproduce the smallest case with synthetic inputs before changing implementation. For a feature, identify the standalone and cloud callers that must keep working, including retry, duplicate, and rollback behavior where applicable.
3. Change the smallest coherent boundary. Keep business rules shared when their semantics match, use focused test doubles at external boundaries, and add regression tests under `tests/` for behavior the existing suite misses.
4. Run the smallest relevant checks first, then apply the corresponding validation in the knowledge map. On CI failures, inspect individual jobs and their conditions. Treat skipped, queued, and failed checks as distinct results.
5. Report the change, the checks that actually ran, remaining risks, and any requested push or deployment status. Update the credential-free handoff when completing a phase. Refresh the local symbol index after indexed Python changes.

For Docker failures, inspect the `-f` argument and the context root. Check the Dockerfile-specific ignore file before changing the root allowlist. Verify the built image with the real entry point or an offline smoke test because a successful build does not establish that imports and configuration work.

For a live operational request, use the [deployment](../../../docs/deployment.md) and [rollback](../../../docs/rollback.md) runbooks. Confirm authorization covers the target, operation, and side effects before running the workflow.
