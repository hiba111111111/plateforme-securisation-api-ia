"""Limiteur de débit à fenêtres fixes (minute / heure / jour), en mémoire.

Algorithme « fixed window » : chaque fenêtre est alignée sur l'horloge UTC
(ex: 14:05:00 → 14:05:59). Un compteur par (clé, fenêtre) est incrémenté à
chaque appel accepté.

Vérification puis incrémentation sous verrou : soit toutes les fenêtres
acceptent l'appel et toutes sont incrémentées, soit l'appel est refusé et
AUCUN compteur ne bouge (un appel refusé ne consomme pas de quota).

Stockage en mémoire : au démarrage, les compteurs des fenêtres en cours sont
reconstruits depuis usage_logs (restore), donc un redémarrage ne remet plus les
quotas à zéro. Limite restante : compteurs non partagés entre plusieurs instances.
En production : même interface avec Redis (INCR + EXPIRE).
"""
import threading
import time
from dataclasses import dataclass

WINDOWS: dict[str, int] = {"minute": 60, "hour": 3600, "day": 86400}


@dataclass(frozen=True)
class WindowState:
    window: str
    limit: int
    used: int
    reset_at: int  # timestamp Unix de fin de fenêtre

    @property
    def remaining(self) -> int:
        return max(0, self.limit - self.used)


@dataclass(frozen=True)
class RateLimitResult:
    allowed: bool
    windows: list[WindowState]
    exceeded: WindowState | None = None
    slots: tuple = ()  # compteurs incrémentés, pour refund()

    @property
    def most_restrictive(self) -> WindowState:
        """Fenêtre la plus proche de sa limite : utilisée pour les en-têtes X-RateLimit-*."""
        return self.exceeded or min(self.windows, key=lambda w: (w.remaining, w.reset_at))

    def headers(self) -> dict[str, str]:
        w = self.most_restrictive
        h = {
            "X-RateLimit-Limit": str(w.limit),
            "X-RateLimit-Remaining": str(w.remaining),
            "X-RateLimit-Reset": str(w.reset_at),
            "X-RateLimit-Window": w.window,
        }
        if not self.allowed:
            h["Retry-After"] = str(max(1, w.reset_at - int(time.time())))
        return h


class FixedWindowRateLimiter:
    def __init__(self, clock=time.time):
        self._counts: dict[tuple[str, str, int], int] = {}
        self._lock = threading.Lock()
        self._clock = clock

    def hit(self, key: str, limits: dict[str, int]) -> RateLimitResult:
        """limits : {"minute": 10, "hour": 100, "day": 1000} (fenêtres au choix)."""
        now = self._clock()
        with self._lock:
            states: list[WindowState] = []
            slots = []
            for window, limit in limits.items():
                size = WINDOWS[window]
                start = int(now // size) * size
                slot = (key, window, start)
                used = self._counts.get(slot, 0)
                state = WindowState(window, limit, used, start + size)
                if used >= limit:
                    return RateLimitResult(False, states + [state], exceeded=state)
                states.append(state)
                slots.append(slot)

            for slot in slots:
                self._counts[slot] = self._counts.get(slot, 0) + 1
            self._purge(now)
            return RateLimitResult(
                True, [WindowState(s.window, s.limit, s.used + 1, s.reset_at) for s in states],
                slots=tuple(slots),
            )

    def refund(self, result: RateLimitResult) -> None:
        """Rend l'appel au client quand le service n'a pas pu le traiter (ex. 503 du modèle IA)."""
        with self._lock:
            for slot in result.slots:
                if self._counts.get(slot, 0) > 0:
                    self._counts[slot] -= 1

    def usage(self, key: str, windows: list[str]) -> dict[str, int]:
        """Consommation courante, sans incrémenter (pour la supervision)."""
        now = self._clock()
        with self._lock:
            return {
                w: self._counts.get((key, w, int(now // WINDOWS[w]) * WINDOWS[w]), 0)
                for w in windows
            }

    def restore(self, key: str, timestamps: list[float]) -> None:
        """Recompte des appels déjà acceptés (horodatages Unix) dans les fenêtres en cours."""
        now = self._clock()
        with self._lock:
            for window, size in WINDOWS.items():
                start = int(now // size) * size
                n = sum(1 for t in timestamps if start <= t <= now)
                if n:
                    slot = (key, window, start)
                    self._counts[slot] = self._counts.get(slot, 0) + n

    def reset(self) -> None:
        with self._lock:
            self._counts.clear()

    def _purge(self, now: float) -> None:
        # Supprime de temps en temps les compteurs de fenêtres terminées
        if len(self._counts) > 10_000:
            self._counts = {
                k: v for k, v in self._counts.items() if k[2] + WINDOWS[k[1]] > now
            }


# Instances partagées par l'application
quota_limiter = FixedWindowRateLimiter()  # quotas par application (clé API)
auth_ip_limiter = FixedWindowRateLimiter()  # login/register par adresse IP
