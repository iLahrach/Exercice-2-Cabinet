"""Cloud API failure handling with synthetic requests and no external services."""

import hmac
import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from cloud import api, db


class DeliveryBoundaries(unittest.TestCase):
    def test_signed_receipt_failure_does_not_expose_payload(self):
        raw = b'{"example":"synthetic"}'
        signature = "sha256=" + hmac.digest(b"fixture", raw, "sha256").hex()
        with (
            patch.dict(os.environ, META_APP_SECRET="fixture"),
            patch.object(api.pipeline, "ingest", side_effect=RuntimeError("private")),
        ):
            response = TestClient(api.webhook).post(
                "/webhook", content=raw, headers={"x-hub-signature-256": signature}
            )
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("private", response.text)

    def test_worker_rejects_invalid_token(self):
        with patch.dict(os.environ, DOMAIN="dispatch"):
            response = TestClient(api.worker).post("/work", json={"token": "invalid"})
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["detail"], "Task failed")

    def test_worker_success_and_unknown_domain(self):
        with (
            patch.dict(os.environ, DOMAIN="dispatch"),
            patch.object(api.pipeline, "work") as work,
        ):
            response = TestClient(api.worker).post(
                "/work", json={"token": "12345678-1234-1234-1234-123456789abc"}
            )
            self.assertEqual(response.status_code, 200)
            work.assert_called_once()
        with self.assertRaises(ValueError), db.connect("unknown"):
            pass
