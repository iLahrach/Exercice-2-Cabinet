# Cabinet handoff

## AI feature branch

- Intake uses deterministic delivery rules. Standalone and cloud request advice for one selected review item after releasing the database connection, using a fixed workflow reason as provider input. The shared UI keeps advice in the current session and shows older `hold` records in the review queue.
- Offline regression tests cover revoked authorization, mismatched and invalid reports, duplicate events and reports, and uncertain delivery. Local coverage passed at 83.09% standalone and 86.72% cloud. Check GitHub Actions for the current feature commit before merging or deploying.

## Previous AI packaging fix

- Commit `2e434d7` fixed AI packaging for both images and added cloud dashboard decision tests. Both images built locally and passed network-disabled smoke tests. Local branch coverage was 87.37% cloud and 83.40% standalone.
- The [pull-request run](https://github.com/iLahrach/Exercice-2-Cabinet/actions/runs/53024566774) passed. The [branch-push run](https://github.com/iLahrach/Exercice-2-Cabinet/actions/runs/53024561030) passed its application job at the last check. Feature-branch image jobs were skipped under the workflow conditions. No feature deployment was performed.

## Production baseline and lessons

- GitHub Actions [verified Cabinet's first Compose cutover](https://github.com/iLahrach/Exercice-2-Cabinet/actions/runs/52014919759), [routine deployment](https://github.com/iLahrach/Exercice-2-Cabinet/actions/runs/52016214431), and [rollback readiness](https://github.com/iLahrach/Exercice-2-Cabinet/actions/runs/52016582558). The rollback readiness run did not revert production.
- Podman Compose 1.5.0 did not handle nested environment-file interpolation or `ps -q SERVICE`. The working implementation uses explicit environment-file paths and running-container labels. The deployment lock descriptor must be closed before launching Compose so persistent Podman processes cannot hold it.
- Google role support was deployed through the [application workflow](https://github.com/iLahrach/Exercice-2-Cabinet/actions/runs/52129305647) and [tunnel workflow](https://github.com/iLahrach/Exercice-2-Cabinet/actions/runs/52129665883). The doctor account was configured at that time. Verify any current assumptions about assigned assistant access without reading or printing account credentials.
