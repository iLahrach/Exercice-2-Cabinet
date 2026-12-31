"""Cloud dashboard AI decisions with synthetic reports and a provider double."""

import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from cabinet_app.ai.decider import APPROVE, HOLD, AIDecision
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

    def request_decisions(self):
        return self.client.post(
            "/api/live",
            json={"action": "ai_decide"},
            headers={"Origin": "http://127.0.0.1:8081"},
        )

    @patch.object(dashboard, "ai_autonomous", return_value=False)
    @patch.object(dashboard, "decide_for_report")
    def test_disabled_ai_does_not_call_provider_or_queue(self, decide, _enabled):
        self.assertEqual(self.request_decisions().status_code, 400)
        decide.assert_not_called()
        self.queue.assert_not_called()

    @patch.object(dashboard, "ai_autonomous", return_value=True)
    @patch.object(dashboard, "decide_for_report")
    def test_only_pending_reports_are_evaluated_without_queueing(
        self, decide, _enabled
    ):
        snapshot = {
            "reports": [
                {"id": 1, "decision": "Non autorisé", "pid": "P01"},
                {"id": 2, "decision": "À vérifier", "pid": None},
                {"id": 3, "decision": "Validé", "pid": "P01"},
            ],
        }
        decide.side_effect = [
            AIDecision(APPROVE, "mock", "fixture", 0, "Synthetic match"),
            AIDecision(HOLD, "mock", "fixture", 0, "Missing patient", safe=False),
        ]
        with patch.object(dashboard.cabinet, "snapshot", return_value=snapshot):
            response = self.request_decisions()
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(
            response.json()["ai_decisions"],
            {
                "1": {
                    "decision": APPROVE,
                    "reason": "Synthetic match",
                    "safe": True,
                    "provider": "mock",
                },
                "2": {
                    "decision": HOLD,
                    "reason": "Missing patient",
                    "safe": False,
                    "provider": "mock",
                },
            },
        )
        self.assertEqual(decide.call_count, 2)
        for call, report_id, can_approve in zip(
            decide.call_args_list, (1, 2), (True, False), strict=True
        ):
            context = call.args[0]
            self.assertIn(f"rapport #{report_id}", context)
            self.assertNotIn("P01", context)
            self.assertEqual(call.kwargs["validate"](APPROVE, context), can_approve)
            self.assertTrue(call.kwargs["validate"](HOLD, context))
        self.queue.assert_not_called()
