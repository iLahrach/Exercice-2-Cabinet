"""Only service credentials from Application Default Credentials, never Meta secrets."""

import base64
import json
import os
from functools import lru_cache
from hashlib import sha256

import google.auth
from google.auth.transport.requests import AuthorizedSession


@lru_cache
def session():
    credentials, _ = google.auth.default(
        scopes=["https://www.googleapis.com/auth/cloud-platform"]
    )
    return AuthorizedSession(credentials)


def enqueue(domain, token, attempt):
    root = os.environ["QUEUE_ROOT"] + "/queues/cabinet-" + domain
    url = os.environ[domain.upper() + "_URL"]
    task = {
        "name": f"{root}/tasks/t-{token}-{attempt}",
        "httpRequest": {
            "url": url + "/work",
            "httpMethod": "POST",
            "headers": {"Content-Type": "application/json"},
            "body": base64.b64encode(
                json.dumps({"token": str(token)}).encode()
            ).decode(),
            "oidcToken": {
                "serviceAccountEmail": os.environ[domain.upper() + "_CALLER"],
                "audience": url,
            },
        },
    }
    result = session().post(
        "https://cloudtasks.googleapis.com/v2/" + root + "/tasks",
        json={"task": task},
        timeout=8,
    )
    if result.status_code != 409:  # replay after publication but before database commit
        result.raise_for_status()


def store(pdf):
    digest = sha256(pdf).hexdigest()
    url = (
        "https://storage.googleapis.com/upload/storage/v1/b/"
        + os.environ["RX_BUCKET"]
        + "/o"
    )
    result = session().post(
        url,
        params={"name": digest, "uploadType": "media", "ifGenerationMatch": 0},
        data=pdf,
        headers={"Content-Type": "application/pdf"},
        timeout=12,
    )
    if result.status_code != 412:
        result.raise_for_status()


def prescription(pdf):
    digest = sha256(pdf).hexdigest()
    url = (
        "https://storage.googleapis.com/storage/v1/b/"
        + os.environ["RX_BUCKET"]
        + "/o/"
        + digest
    )
    result = session().get(url, params={"alt": "media"}, timeout=12)
    result.raise_for_status()
    if sha256(result.content).hexdigest() != digest:
        raise ValueError("Prescription digest mismatch")
    return result.content
