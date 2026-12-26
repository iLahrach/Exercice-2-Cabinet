"""Exercise public simulation routing without opening any application database."""

import importlib
import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from starlette.responses import JSONResponse


class PublicRoutes(unittest.TestCase):
    def setUp(self):
        with patch.dict(os.environ, CABINET_DEMO_HOST="demo-test.trycloudflare.com"):
            self.public = importlib.import_module("cabinet_app.public_demo")
        self.host = "https://demo-test.trycloudflare.com"
        self.host_patch = patch.object(
            self.public, "HOST", "demo-test.trycloudflare.com"
        )
        self.host_patch.start()
        self.addCleanup(self.host_patch.stop)
        self.client = TestClient(self.public.app, base_url=self.host)

    def test_assets_and_forbidden_routes(self):
        self.assertIn("données fictives", self.client.get("/").text)
        self.assertEqual(self.client.get("/ui.js").status_code, 200)
        self.assertEqual(self.client.get("/live").status_code, 403)
        self.assertEqual(
            self.client.get("/", headers={"Host": "other.test"}).status_code, 403
        )
        self.assertEqual(
            self.client.post(
                "/api/simulation", headers={"Origin": "https://other.test"}
            ).status_code,
            403,
        )

    def test_forwarded_requests_use_loopback_origin(self):
        async def dashboard(scope, receive, send):
            headers = dict(scope["headers"])
            self.assertEqual(
                headers[b"host"], b"127.0.0.1:" + str(self.public.UI_PORT).encode()
            )
            if scope["method"] == "POST":
                self.assertEqual(headers[b"origin"], b"http://" + headers[b"host"])
            await JSONResponse({"ok": True})(scope, receive, send)

        with patch.object(self.public, "dashboard", dashboard):
            self.assertEqual(self.client.get("/style.css").status_code, 200)
            response = self.client.post(
                "/api/simulation", headers={"Origin": self.host}
            )
            self.assertEqual(response.json(), {"ok": True})
