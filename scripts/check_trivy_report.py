"""Enforce the release policy without printing secret matches or file contents."""

import json
import sys

with open(sys.argv[1], encoding="utf-8") as stream:
    report = json.load(stream)

if not report.get("SchemaVersion") or not report.get("Results"):
    sys.exit("Image scan produced no usable results")

failed = False
for result in report.get("Results", []):
    for issue in result.get("Vulnerabilities") or []:
        if issue.get("Severity") in {"HIGH", "CRITICAL"}:
            failed = True
            print(
                "::error title=Image vulnerability::"
                f"{issue.get('VulnerabilityID')} {issue.get('PkgName')} "
                f"{issue.get('Severity')} fixed in {issue.get('FixedVersion') or 'unavailable'}"
            )
    if result.get("Secrets"):
        failed = True
        print(
            "::error title=Image secret policy::Secret findings detected; contents withheld"
        )
if failed:
    sys.exit(1)
print("Image security policy passed")
