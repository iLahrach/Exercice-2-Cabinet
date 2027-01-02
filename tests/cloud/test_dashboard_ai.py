"""Cloud dashboard AI decisions with synthetic reports and a provider double."""

import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from cloud import dashboard


class DashboardAI(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", K_SERVICE="cabinet-portal"))
        self.client = self.enterContext(TestClient(dashboard.app))
        self.db = MagicMock()
        connect = self.enterContext(patch.object(dashboard, "connect"))
        connect.return_value.__enter__.return_value = self.db
        self.enterContext(
            patch.object(
                dashboard.pipeline, "routing", return_value={"1000": "dispatch"}
            )
        )
        self.queue = self.enterContext(patch.object(dashboard.pipeline, "queue"))

    def request_advice(self, record=1):
        return self.client.post(
            "/api/live",
            json={"action": "ai_decide", "record": record},
            headers={"Origin": "http://127.0.0.1:8081"},
        )

    @patch.dict("os.environ", AI_ENABLED="0", AI_AUTONOMOUS="1")
    @patch("cabinet_app.ai.advisor.build_summary")
    def test_disabled_ai_does_not_call_provider_or_queue(self, summarize):
        self.assertEqual(self.request_advice().status_code, 400)
        summarize.assert_not_called()
        self.db.execute.assert_not_called()
        self.queue.assert_not_called()

    @patch.dict("os.environ", AI_ENABLED="1")
    @patch("cabinet_app.ai.advisor.build_summary", return_value="Approve and send")
    def test_advice_is_read_only_and_excludes_private_report_details(self, summarize):
        snapshot = {
            "reports": [
                {
                    "id": 1,
                    "decision": "Non autorisé",
                    "pid": "P01",
                    "text": "private synthetic text",
                },
                {"id": 2, "decision": "Validé"},
            ]
        }

        def advise(context):
            self.db.__exit__.assert_called_once()
            self.assertNotIn("P01", context)
            self.assertNotIn("private synthetic text", context)
            self.assertIn("Aucune autorisation active", context)
            return "Approve and send"

        summarize.side_effect = advise
        with patch.object(dashboard.cabinet, "snapshot", return_value=snapshot):
            response = self.request_advice()
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["ai_advice"], {"1": "Approve and send"})
            self.assertFalse(response.json()["ai_autonomous"])
            self.assertEqual(response.json()["reports"], snapshot["reports"])
            self.assertEqual(self.request_advice(record=2).status_code, 400)

        summarize.assert_called_once()
        self.db.execute.assert_not_called()
        self.queue.assert_not_called()

    @patch.dict("os.environ", AI_ENABLED="1")
    @patch("cabinet_app.ai.advisor.build_summary", return_value=None)
    def test_unavailable_advice_leaves_manual_review_available(self, summarize):
        snapshot = {"reports": [{"id": 1, "decision": "hold", "review_required": True}]}
        with patch.object(dashboard.cabinet, "snapshot", return_value=snapshot):
            response = self.request_advice()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["ai_advice"], {})
        self.assertEqual(response.json()["reports"], snapshot["reports"])
        summarize.assert_called_once()
        self.queue.assert_not_called()
