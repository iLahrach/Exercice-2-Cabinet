"""Tests for the optional AI package."""

import os
import unittest
from unittest.mock import patch

import cabinet_app.ai.advisor
import cabinet_app.ai.chat
import cabinet_app.ai.classifier
from cabinet_app.ai.advisor import build_summary
from cabinet_app.ai.chat import answer, get_provider
from cabinet_app.ai.classifier import classify_with_ai
from cabinet_app.ai.decider import APPROVE, HOLD, NONE, REJECT, decide_for_report
from cabinet_app.ai.guardrails import audit, strip_identifiers
from cabinet_app.ai.mock import MockProvider
from cabinet_app.ai.nim import NVIDIANIMProvider


class GuardrailsTests(unittest.TestCase):
    def test_strips_patient_id(self):
        self.assertEqual(
            strip_identifiers("Ordonnance pour P01"), "Ordonnance pour [ID_PATIENT]"
        )

    def test_strips_multiple_patient_ids(self):
        self.assertEqual(
            strip_identifiers("P01 et P02 sont differents"),
            "[ID_PATIENT] et [ID_PATIENT] sont differents",
        )

    def test_strips_phone_number(self):
        result = strip_identifiers("Appelez le +33 6 01 02 03 04")
        self.assertNotIn("06", result)
        self.assertIn("[PHONE]", result)

    def test_strips_date_of_birth(self):
        result = strip_identifiers("Né le 12/05/1980")
        self.assertIn("[DATE_DE_NAISSANCE]", result)
        self.assertNotIn("1980", result)

    def test_empty_text_unchanged(self):
        self.assertEqual(strip_identifiers(""), "")
        self.assertIsNone(strip_identifiers(None))

    def test_audit_contains_no_content(self):
        payload = strip_identifiers("Ordonnance pour P01")
        record = audit("mock", "stub-v1", payload)
        self.assertEqual(record["provider"], "mock")
        self.assertEqual(record["model"], "stub-v1")
        self.assertEqual(record["payload_chars"], len(payload))
        self.assertNotIn("P01", str(record))
        self.assertNotIn("Ordonnance", str(record))


class ClassifierTests(unittest.TestCase):
    def test_disabled_returns_none(self):
        with patch("cabinet_app.ai.classifier.get_provider", return_value=None):
            self.assertIsNone(classify_with_ai("ordonnance P01"))

    def test_mock_provider_returns_ordonnance(self):
        with patch(
            "cabinet_app.ai.classifier.get_provider", return_value=MockProvider()
        ):
            self.assertEqual(
                classify_with_ai("Ceci est une ordonnance médicale"), "ordonnance"
            )

    def test_mock_provider_returns_bilan(self):
        with patch(
            "cabinet_app.ai.classifier.get_provider", return_value=MockProvider()
        ):
            self.assertEqual(classify_with_ai("Bilan de laboratoire complet"), "bilan")

    def test_mock_provider_returns_inconnu(self):
        with patch(
            "cabinet_app.ai.classifier.get_provider", return_value=MockProvider()
        ):
            self.assertEqual(classify_with_ai("Texte sans mot clé"), "inconnu")

    def test_strips_patient_id_before_provider_call(self):
        seen = []

        class RecordingProvider:
            def classify(self, text):
                seen.append(text)
                return "ordonnance"

            def summarize(self, context):
                return "résumé"

        with patch(
            "cabinet_app.ai.classifier.get_provider", return_value=RecordingProvider()
        ):
            classify_with_ai("Ordonnance pour P01 et P02")
            self.assertEqual(len(seen), 1)
            self.assertNotIn("P01", seen[0])
            self.assertNotIn("P02", seen[0])
            self.assertIn("[ID_PATIENT]", seen[0])

    def test_provider_failure_returns_none(self):
        class FailingProvider:
            def classify(self, text):
                raise RuntimeError("provider down")

        with patch(
            "cabinet_app.ai.classifier.get_provider", return_value=FailingProvider()
        ):
            self.assertIsNone(classify_with_ai("ordonnance P01"))

    def test_unknown_provider_returns_none(self):
        with (
            patch("cabinet_app.ai.classifier.ai_enabled", return_value=True),
            patch("cabinet_app.ai.classifier.ai_provider", return_value="inconnu"),
        ):
            self.assertIsNone(classify_with_ai("ordonnance P01"))

    def test_get_provider_disabled_returns_none(self):
        with patch("cabinet_app.ai.classifier.ai_enabled", return_value=False):
            self.assertIsNone(get_provider())

    def test_get_provider_init_failure_returns_none(self):
        class FailingProvider:
            def __init__(self):
                raise RuntimeError("boom")

        with (
            patch("cabinet_app.ai.classifier.ai_enabled", return_value=True),
            patch("cabinet_app.ai.classifier.ai_provider", return_value="mock"),
            patch.dict(cabinet_app.ai.classifier._PROVIDERS, {"mock": FailingProvider}),
        ):
            from cabinet_app.ai.classifier import get_provider

            self.assertIsNone(get_provider())


class AdvisorTests(unittest.TestCase):
    def test_disabled_returns_none(self):
        with patch("cabinet_app.ai.advisor.get_provider", return_value=None):
            self.assertIsNone(build_summary("Contexte quelconque"))

    def test_mock_provider_returns_summary(self):
        with patch("cabinet_app.ai.advisor.get_provider", return_value=MockProvider()):
            result = build_summary("Patient P01, décision: Non autorisé")
            self.assertIsNotNone(result)
            self.assertIn("autorisation active", result)

    def test_summary_is_read_only(self):
        with patch("cabinet_app.ai.advisor.get_provider", return_value=MockProvider()):
            result = build_summary("Contexte quelconque")
            forbidden = ("transmettre", "autoriser", "révoquer", "envoi")
            lowered = result.lower()
            for word in forbidden:
                self.assertNotIn(word, lowered)

    def test_strips_patient_id_from_context(self):
        seen = []

        class RecordingProvider:
            def classify(self, text):
                return "inconnu"

            def summarize(self, context):
                seen.append(context)
                return "résumé"

        with patch(
            "cabinet_app.ai.advisor.get_provider", return_value=RecordingProvider()
        ):
            build_summary("Patient P01 doit être revu")
            self.assertEqual(len(seen), 1)
            self.assertNotIn("P01", seen[0])
            self.assertIn("[ID_PATIENT]", seen[0])

    def test_different_decisions_produce_different_summaries(self):
        provider = MockProvider()
        non_autorise = provider.summarize("Patient P01, décision: Non autorisé")
        a_verifier = provider.summarize("Patient P01, décision: À vérifier")
        nouvelle = provider.summarize(
            "Patient P01, décision: Nouvelle autorisation requise"
        )
        self.assertNotEqual(non_autorise, a_verifier)
        self.assertNotEqual(a_verifier, nouvelle)
        self.assertNotEqual(non_autorise, nouvelle)

    def test_non_autorise_mentions_authorization(self):
        provider = MockProvider()
        result = provider.summarize("Patient P01, décision: Non autorisé")
        self.assertIn("autorisation", result.lower())

    def test_a_verifier_mentions_relecture(self):
        provider = MockProvider()
        result = provider.summarize("Patient P01, décision: À vérifier")
        self.assertIn("relecture", result.lower())

    def test_nouvelle_autorisation_mentions_version(self):
        provider = MockProvider()
        result = provider.summarize(
            "Patient P01, décision: Nouvelle autorisation requise"
        )
        self.assertIn("version", result.lower())

    def test_patient_id_masked_in_summary(self):
        provider = MockProvider()
        result = provider.summarize("Patient P01, décision: À vérifier")
        self.assertNotIn("P01", result)
        self.assertIn("identifiant patient a été détecté et masqué", result)

    def test_no_context_returns_default(self):
        provider = MockProvider()
        result = provider.summarize("")
        self.assertEqual(result, "Aucune information à résumer.")
        result = provider.summarize(None)
        self.assertEqual(result, "Aucune information à résumer.")

    def test_bilan_a_verifier_mentions_confirmation(self):
        provider = MockProvider()
        result = provider.summarize(
            "Patient P01, décision: À vérifier, bilan de laboratoire"
        )
        self.assertIn("confirmation", result.lower())

    def test_unknown_provider_returns_none(self):
        with (
            patch("cabinet_app.ai.advisor.ai_enabled", return_value=True),
            patch("cabinet_app.ai.advisor.ai_provider", return_value="inconnu"),
        ):
            from cabinet_app.ai.advisor import get_provider

            self.assertIsNone(get_provider())

    def test_build_summary_provider_raises_returns_none(self):
        class FailingProvider:
            def summarize(self, context):
                raise RuntimeError("down")

        with patch(
            "cabinet_app.ai.advisor.get_provider", return_value=FailingProvider()
        ):
            self.assertIsNone(build_summary("contexte"))

    def test_get_provider_disabled_returns_none(self):
        with patch("cabinet_app.ai.advisor.ai_enabled", return_value=False):
            from cabinet_app.ai.advisor import get_provider

            self.assertIsNone(get_provider())

    def test_get_provider_init_failure_returns_none(self):
        class FailingProvider:
            def __init__(self):
                raise RuntimeError("boom")

        with (
            patch("cabinet_app.ai.advisor.ai_enabled", return_value=True),
            patch("cabinet_app.ai.advisor.ai_provider", return_value="mock"),
            patch.dict(cabinet_app.ai.advisor._PROVIDERS, {"mock": FailingProvider}),
        ):
            from cabinet_app.ai.advisor import get_provider

            self.assertIsNone(get_provider())


class DeciderTests(unittest.TestCase):
    def test_disabled_returns_none(self):
        with patch("cabinet_app.ai.decider.ai_autonomous", return_value=False):
            result = decide_for_report("Patient P01, décision: Validé")
            self.assertEqual(result.decision, NONE)
            self.assertTrue(result.safe)

    def test_mock_decide_approve_valid_bilan(self):
        provider = MockProvider()
        self.assertEqual(
            provider.decide(
                "Patient [ID_PATIENT], décision déterministe: Validé, texte: bilan de laboratoire complet"
            ),
            APPROVE,
        )

    def test_mock_decide_reject_non_autorise(self):
        provider = MockProvider()
        self.assertEqual(
            provider.decide(
                "Patient [ID_PATIENT], décision déterministe: Non autorisé, texte: bilan P01"
            ),
            REJECT,
        )

    def test_mock_decide_hold_a_verifier(self):
        provider = MockProvider()
        self.assertEqual(
            provider.decide(
                "Patient [ID_PATIENT], décision déterministe: À vérifier, texte: bilan sans identifiant"
            ),
            HOLD,
        )

    def test_mock_decide_hold_nouvelle_autorisation(self):
        provider = MockProvider()
        self.assertEqual(
            provider.decide(
                "Patient [ID_PATIENT], décision déterministe: Nouvelle autorisation requise, texte: bilan P01 v2"
            ),
            HOLD,
        )

    def test_decider_autonomous_returns_mock_decision(self):
        with (
            patch("cabinet_app.ai.decider.ai_autonomous", return_value=True),
            patch("cabinet_app.ai.decider.ai_provider", return_value="mock"),
        ):
            result = decide_for_report(
                "Patient [ID_PATIENT], décision déterministe: Non autorisé, texte: bilan P01",
                validate=lambda d, c: True,
            )
            self.assertEqual(result.decision, REJECT)
            self.assertTrue(result.safe)
            self.assertEqual(result.provider, "mock")

    def test_decider_validate_rejects_unsafe_approve(self):
        with (
            patch("cabinet_app.ai.decider.ai_autonomous", return_value=True),
            patch("cabinet_app.ai.decider.ai_provider", return_value="mock"),
        ):
            result = decide_for_report(
                "Patient [ID_PATIENT], décision déterministe: Validé, texte: bilan",
                validate=lambda d, c: d != APPROVE,
            )
            self.assertEqual(result.decision, APPROVE)
            self.assertFalse(result.safe)

    def test_decider_no_context_returns_none(self):
        with patch("cabinet_app.ai.decider.ai_autonomous", return_value=True):
            result = decide_for_report("")
            self.assertEqual(result.decision, NONE)

    def test_audit_contains_no_decision_content(self):
        result = decide_for_report("Patient P01, décision: Validé")
        self.assertNotIn("P01", str(result))
        self.assertNotIn("bilan", str(result).lower())

    def test_disable_ai_autonomous_false_ai_disabled(self):
        with patch("cabinet_app.ai.decider.ai_autonomous", return_value=False):
            result = decide_for_report(
                "Patient [ID_PATIENT], décision déterministe: Non autorisé, texte: bilan P01",
                validate=lambda d, c: True,
            )
            self.assertEqual(result.decision, NONE)
            self.assertTrue(result.safe)


class ChatTests(unittest.TestCase):
    def test_answer_disabled_returns_none(self):
        with patch.dict(os.environ, {"AI_ENABLED": "0"}, clear=False):
            self.assertIsNone(answer("question", "context"))

    def test_get_provider_mock_when_enabled(self):
        with patch.dict(
            os.environ, {"AI_ENABLED": "1", "AI_PROVIDER": "mock"}, clear=False
        ):
            import importlib

            import cabinet_app.ai.config as cfg

            importlib.reload(cfg)
            self.assertTrue(cfg.ai_enabled())
            provider = get_provider()
            self.assertIsInstance(provider, MockProvider)

    def test_answer_returns_summary_when_enabled(self):
        with patch.dict(
            os.environ, {"AI_ENABLED": "1", "AI_PROVIDER": "mock"}, clear=False
        ):
            result = answer(
                "Question sur P01", "Contexte: Patient P01, décision: À vérifier"
            )
            self.assertIsNotNone(result)
            self.assertNotIn("P01", result)

    def test_answer_strips_identifiers(self):
        with patch.dict(
            os.environ, {"AI_ENABLED": "1", "AI_PROVIDER": "mock"}, clear=False
        ):
            result = answer("Question sur P01", "Contexte quelconque")
            self.assertIsNotNone(result)
            self.assertNotIn("P01", result)

    def test_unknown_provider_returns_none(self):
        with (
            patch("cabinet_app.ai.chat.ai_enabled", return_value=True),
            patch("cabinet_app.ai.chat.ai_provider", return_value="inconnu"),
        ):
            self.assertIsNone(get_provider())

    def test_answer_provider_raises_returns_none(self):
        class FailingProvider:
            def summarize(self, context):
                raise RuntimeError("down")

        with patch("cabinet_app.ai.chat.get_provider", return_value=FailingProvider()):
            self.assertIsNone(answer("question", "context"))

    def test_get_provider_disabled_returns_none(self):
        with patch("cabinet_app.ai.chat.ai_enabled", return_value=False):
            self.assertIsNone(get_provider())

    def test_get_provider_init_failure_returns_none(self):
        class FailingProvider:
            def __init__(self):
                raise RuntimeError("boom")

        with (
            patch("cabinet_app.ai.chat.ai_enabled", return_value=True),
            patch("cabinet_app.ai.chat.ai_provider", return_value="mock"),
            patch.dict(cabinet_app.ai.chat._PROVIDERS, {"mock": FailingProvider}),
        ):
            self.assertIsNone(get_provider())


class NIMTests(unittest.TestCase):
    def test_init_raises_without_api_key(self):
        with patch.dict(os.environ, {"NVIDIA_API_KEY": ""}, clear=False):
            with self.assertRaises(ValueError):
                NVIDIANIMProvider()

    def test_headers_with_api_key(self):
        with patch.dict(os.environ, {"NVIDIA_API_KEY": "test-key-123"}, clear=False):
            provider = NVIDIANIMProvider()
            headers = provider._headers()
            self.assertEqual(headers["Authorization"], "Bearer test-key-123")
            self.assertEqual(headers["Content-Type"], "application/json")

    @patch("cabinet_app.ai.nim.httpx.Client")
    def test_classify_posts_and_returns_label(self, mock_client):
        with patch.dict(os.environ, {"NVIDIA_API_KEY": "test-key-123"}, clear=False):
            provider = NVIDIANIMProvider()
            mock_resp = (
                mock_client.return_value.__enter__.return_value.post.return_value
            )
            mock_resp.raise_for_status.return_value = None
            mock_resp.json.return_value = {
                "choices": [{"message": {"content": "ordonnance"}}]
            }
            result = provider.classify("ordonnance médicale")
            self.assertEqual(result, "ordonnance")
            mock_client.return_value.__enter__.return_value.post.assert_called_once()

    @patch("cabinet_app.ai.nim.httpx.Client")
    def test_summarize_returns_summary(self, mock_client):
        with patch.dict(os.environ, {"NVIDIA_API_KEY": "test-key-123"}, clear=False):
            provider = NVIDIANIMProvider()
            mock_resp = (
                mock_client.return_value.__enter__.return_value.post.return_value
            )
            mock_resp.raise_for_status.return_value = None
            mock_resp.json.return_value = {
                "choices": [{"message": {"content": "Résumé du bilan"}}]
            }
            result = provider.summarize("Contexte bilan de laboratoire")
            self.assertEqual(result, "Résumé du bilan")

    @patch("cabinet_app.ai.nim.httpx.Client")
    def test_decide_returns_approve(self, mock_client):
        with patch.dict(os.environ, {"NVIDIA_API_KEY": "test-key-123"}, clear=False):
            provider = NVIDIANIMProvider()
            mock_resp = (
                mock_client.return_value.__enter__.return_value.post.return_value
            )
            mock_resp.raise_for_status.return_value = None
            mock_resp.json.return_value = {
                "choices": [{"message": {"content": "approve"}}]
            }
            result = provider.decide(
                "Patient [ID_PATIENT], décision déterministe: Validé, texte: bilan de laboratoire"
            )
            self.assertEqual(result, "approve")

    @patch("cabinet_app.ai.nim.httpx.Client")
    def test_decide_returns_none_on_unparsable(self, mock_client):
        with patch.dict(os.environ, {"NVIDIA_API_KEY": "test-key-123"}, clear=False):
            provider = NVIDIANIMProvider()
            mock_resp = (
                mock_client.return_value.__enter__.return_value.post.return_value
            )
            mock_resp.raise_for_status.return_value = None
            mock_resp.json.return_value = {
                "choices": [{"message": {"content": "maybe"}}]
            }
            result = provider.decide("quelque chose")
            self.assertEqual(result, "none")

    @patch("cabinet_app.ai.nim.httpx.Client")
    def test_decide_returns_none_on_error(self, mock_client):
        with patch.dict(os.environ, {"NVIDIA_API_KEY": "test-key-123"}, clear=False):
            provider = NVIDIANIMProvider()
            mock_client.return_value.__enter__.return_value.post.side_effect = (
                Exception("network down")
            )
            result = provider.decide("quelque chose")
            self.assertEqual(result, "none")


if __name__ == "__main__":
    unittest.main()
