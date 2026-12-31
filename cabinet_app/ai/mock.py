"""Mock AI provider -- deterministic, no network, no API key. Default for exercises."""

import re


class MockProvider:
    """Deterministic stub provider.

    Classifies as ``ordonnance`` when the text contains prescription-like
    keywords, ``bilan`` when it contains lab-like keywords, otherwise
    ``inconnu``. Summaries are context-aware: different decisions produce
    different advisory sentences. No network call, no secret, no external
    dependency.
    """

    _ORDONNANCE = re.compile(r"\b(?:ordonnance|prescription|rx)\b", re.I)
    _BILAN = re.compile(r"\b(?:bilan|analyses?|laboratoire)\b", re.I)
    _PATIENT_ID = re.compile(r"\bP\d{2,6}\b", re.I)

    def classify(self, text: str) -> str:
        if not text:
            return "inconnu"
        if self._ORDONNANCE.search(text):
            return "ordonnance"
        if self._BILAN.search(text):
            return "bilan"
        return "inconnu"

    def summarize(self, context: str) -> str:
        if not context:
            return "Aucune information à résumer."

        decision = None
        for label in ("Non autorisé", "À vérifier", "Nouvelle autorisation requise"):
            if label in context:
                decision = label
                break

        has_patient_id = bool(self._PATIENT_ID.search(context))
        is_bilan = bool(self._BILAN.search(context))

        if decision == "Non autorisé":
            base = (
                "ce bilan n'est pas associé à une autorisation active. "
                "Vérifiez le dossier patient avant d'autoriser toute transmission."
            )
        elif decision == "À vérifier":
            base = (
                "ce bilan manque d'éléments d'identification ou de cohérence. "
                "Relecture recommandée avant toute décision d'envoi."
            )
        elif decision == "Nouvelle autorisation requise":
            base = (
                "une nouvelle autorisation est nécessaire pour ce document. "
                "L'autorisation précédente ne couvre pas cette version."
            )
        else:
            base = (
                "dossier en attente de revue médicale. "
                "Aucun constat autonome -- le médecin décide."
            )

        if has_patient_id:
            base += " Un identifiant patient a été détecté et masqué pour l'appel IA."

        if is_bilan and decision == "À vérifier":
            base += " Les bilans sans identifiant patient valide nécessitent une confirmation explicite."

        return base

    def decide(self, context: str) -> str:
        """Return an autonomous decision: 'approve', 'reject', 'hold', or 'none'.

        Deterministic, context-aware: no network, no API key, no external
        dependency. Decisions are based on the decision label detected in the
        context and the presence of a patient identifier (real or stripped).
        """
        if not context:
            return "none"

        has_patient_id = bool(
            self._PATIENT_ID.search(context) or "[ID_PATIENT]" in context
        )
        is_bilan = bool(self._BILAN.search(context))

        if "Non autorisé" in context:
            # No active permit → reject
            return "reject"
        if "Nouvelle autorisation requise" in context:
            # Previous permit doesn't cover this version → hold
            return "hold"
        if "À vérifier" in context:
            # Missing identification or coherence → hold
            return "hold"
        if is_bilan and has_patient_id:
            # Valid bilan with patient ID (or stripped placeholder) → approve
            return "approve"
        return "none"
