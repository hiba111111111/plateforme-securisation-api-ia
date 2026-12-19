"""Service intelligent de démonstration : analyse de sentiment multilingue.

Modèle : lxyuan/distilbert-base-multilingual-cased-sentiments-student
  - DistilBERT multilingue (FR, EN, AR, ES, ...) distillé depuis un modèle
    zero-shot plus grand ; 3 classes : positive / neutral / negative.
  - Pré-entraîné : aucune donnée personnelle n'est utilisée pour l'entraînement.

Le chargement (~500 Mo au premier lancement) se fait en arrière-plan au
démarrage : l'API reste disponible et l'endpoint IA répond 503 tant que le
modèle n'est pas prêt.
"""
import logging
import threading
import time
from enum import StrEnum
from typing import Protocol

logger = logging.getLogger("apisec.ai")

LABELS_FR = {"positive": "positif", "neutral": "neutre", "negative": "négatif"}

LIMITATIONS = [
    "Le score de confiance est une probabilité estimée par le modèle, pas une certitude.",
    "Ironie, sarcasme et second degré sont souvent mal interprétés.",
    "Les textes très courts, mélangeant plusieurs langues ou très techniques sont moins fiables.",
    "Le texte est tronqué à 512 tokens (environ 300 à 400 mots).",
]


class ModelStatus(StrEnum):
    NOT_LOADED = "not_loaded"
    LOADING = "loading"
    READY = "ready"
    ERROR = "error"


class SentimentAnalyzer(Protocol):
    model_name: str
    status: ModelStatus

    def predict(self, text: str) -> dict[str, float]:
        """Retourne les probabilités par label : {"positive": .., "neutral": .., "negative": ..}"""
        ...


class TransformersSentimentAnalyzer:
    def __init__(self, model_name: str, cache_dir: str | None = None):
        self.model_name = model_name
        self.cache_dir = cache_dir
        self.status = ModelStatus.NOT_LOADED
        self.load_seconds: float | None = None
        self._pipeline = None
        self._lock = threading.Lock()  # inférence CPU sérialisée

    def load_in_background(self) -> threading.Thread:
        t = threading.Thread(target=self.load, name="ai-model-loader", daemon=True)
        t.start()
        return t

    def load(self) -> None:
        self.status = ModelStatus.LOADING
        start = time.perf_counter()
        try:
            from transformers import pipeline  # import lourd : seulement ici

            self._pipeline = pipeline(
                "text-classification",
                model=self.model_name,
                top_k=None,  # renvoie les scores de toutes les classes
                truncation=True,
                max_length=512,
                device=-1,  # CPU
                model_kwargs={"cache_dir": self.cache_dir} if self.cache_dir else {},
            )
            self.load_seconds = round(time.perf_counter() - start, 2)
            self.status = ModelStatus.READY
            logger.info("Modèle IA prêt (%s) en %ss", self.model_name, self.load_seconds)
        except Exception:
            self.status = ModelStatus.ERROR
            logger.exception("Échec du chargement du modèle IA")

    def predict(self, text: str) -> dict[str, float]:
        return self.predict_timed(text)[0]

    def predict_timed(self, text: str) -> tuple[dict[str, float], float, float]:
        """Retourne (scores, attente du modèle en ms, calcul pur en ms).

        L'inférence est sérialisée (un seul modèle en mémoire) : sous charge, une
        requête attend son tour. Séparer attente et calcul évite d'attribuer au
        modèle un temps qui relève en réalité de la file d'attente.
        """
        if self.status != ModelStatus.READY or self._pipeline is None:
            raise RuntimeError("Modèle non disponible")
        t0 = time.perf_counter()
        with self._lock:
            t1 = time.perf_counter()
            raw = self._pipeline(text)
            t2 = time.perf_counter()
        # Selon la version, le pipeline renvoie [[{...}]] ou [{...}]
        items = raw[0] if raw and isinstance(raw[0], list) else raw
        scores = {item["label"].lower(): float(item["score"]) for item in items}
        return scores, (t1 - t0) * 1000, (t2 - t1) * 1000


def build_prediction(
    scores: dict[str, float], threshold: float, model_name: str, inference_ms: float
) -> dict:
    """Met en forme une prédiction avec ses limites (exigence de la fiche)."""
    label, confidence = max(scores.items(), key=lambda kv: kv[1])
    uncertain = confidence < threshold
    return {
        "label": label,
        "label_fr": LABELS_FR.get(label, label),
        "confidence": round(confidence, 4),
        "scores": {k: round(v, 4) for k, v in sorted(scores.items(), key=lambda kv: -kv[1])},
        "is_uncertain": uncertain,
        "interpretation": (
            f"Prédiction incertaine (confiance < {threshold:.0%}) : à vérifier par un humain."
            if uncertain
            else "Prédiction probable, mais pas certaine."
        ),
        "model": model_name,
        "inference_ms": round(inference_ms, 2),
        "limitations": LIMITATIONS,
    }
