# Cabinet rollback

The deployment script restores the previous application snapshot if startup or verification fails. The workflow remains failed after restoration. A manual rollback is available through the protected GitHub Actions maintenance operation with the original deployment run number. The host rejects a stale rollback.

Snapshots retain the image digest, Compose configuration, non-secret configuration references, timestamp and schema compatibility record. Keep the previous image available in GHCR. A successful rollback clears the previous pointer to prevent accidental repeated switching.

SQLite initialization runs at application startup. Application rollback does not reverse database changes. Review compatibility and take a verified consistent backup before release. Destructive or irreversible changes require explicit approval and a separately rehearsed recovery plan. If rollback fails, stop further releases and follow the approved recovery procedure.
