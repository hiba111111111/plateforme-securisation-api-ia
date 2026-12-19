"""Tests du VRAI modèle DistilBERT (lents : téléchargement + inférence).

Désactivés par défaut. Pour les lancer :
    RUN_SLOW=1 pytest tests/test_ai_real_model.py        (Linux/Mac / Git Bash)
    $env:RUN_SLOW=1; pytest tests/test_ai_real_model.py  (PowerShell)

Couvrent l'exigence A.5 « Tests du service IA : exemples représentatifs,
cas ambigus et entrée non exploitable ».
"""
import os

import pytest

from ai.sentiment import ModelStatus, TransformersSentimentAnalyzer, build_prediction
from app.core.config import get_settings

pytestmark = pytest.mark.skipif(os.getenv("RUN_SLOW") != "1", reason="RUN_SLOW=1 requis")


@pytest.fixture(scope="module")
def analyzer():
    a = TransformersSentimentAnalyzer(get_settings().AI_MODEL_NAME)
    a.load()
    assert a.status == ModelStatus.READY
    return a


def _label(analyzer, text):
    return max(analyzer.predict(text).items(), key=lambda kv: kv[1])[0]


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Ce service est excellent, je suis très satisfait !", "positive"),
        ("Livraison rapide et produit de grande qualité.", "positive"),
        ("C'est une catastrophe, je suis extrêmement déçu.", "negative"),
        ("Le support ne répond jamais, c'est inadmissible.", "negative"),
        ("This product is amazing, I love it!", "positive"),
    ],
)
def test_representative_examples(analyzer, text, expected):
    assert _label(analyzer, text) == expected


# ---- Limites connues du modèle (mesurées, documentées dans le rapport) ----

KNOWN_ERRORS = [
    # texte, label attendu, ce que le modèle prédit réellement
    ("Terrible experience, never buying again.", "negative"),  # → neutral 0.43
    ("Terrible experience.", "negative"),  # → positive 0.56
    ("Le colis est arrivé mardi.", "neutral"),  # → negative 0.51
]


@pytest.mark.parametrize("text, expected", KNOWN_ERRORS)
@pytest.mark.xfail(strict=True, reason="Limite connue du modèle DistilBERT student")
def test_known_model_errors(analyzer, text, expected):
    assert _label(analyzer, text) == expected


@pytest.mark.parametrize("text, _expected", KNOWN_ERRORS)
def test_known_errors_are_flagged_uncertain(analyzer, text, _expected):
    """Le garde-fou fonctionne : ces erreurs ont une confiance sous le seuil,
    donc l'API les présente comme « incertaines, à vérifier par un humain »."""
    pred = build_prediction(
        analyzer.predict(text), get_settings().AI_CONFIDENCE_THRESHOLD, analyzer.model_name, 0
    )
    assert pred["is_uncertain"] is True


@pytest.mark.xfail(strict=True, reason="Sarcasme non détecté, avec une confiance > seuil")
def test_sarcasm_known_limitation(analyzer):
    assert _label(analyzer, "Bravo, encore une panne, vraiment génial...") == "negative"


def test_scores_are_probabilities(analyzer):
    scores = analyzer.predict("Le produit est correct.")
    assert set(scores) == {"positive", "neutral", "negative"}
    assert abs(sum(scores.values()) - 1) < 1e-3


def test_ambiguous_text_has_lower_confidence(analyzer):
    clear = max(analyzer.predict("J'adore ce produit, il est parfait !").values())
    mixed = max(analyzer.predict("Le produit est beau mais la livraison était horrible.").values())
    assert mixed < clear


def test_long_text_is_truncated_not_crashing(analyzer):
    scores = analyzer.predict("Très bon produit. " * 500)
    assert scores


def test_prediction_format(analyzer):
    pred = build_prediction(analyzer.predict("Super !"), 0.6, analyzer.model_name, 12.3)
    assert {"label", "confidence", "is_uncertain", "limitations"} <= set(pred)
