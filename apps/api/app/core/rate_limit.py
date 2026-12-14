"""Rate limiter simple en mémoire.

Pour Phase 1, mono-process. En Phase 2+, remplacer le backend par Redis
(même interface) pour partager l'état entre workers.
"""
import time
from collections import defaultdict
from threading import Lock

from fastapi import HTTPException, status

# (bucket_key) -> list[timestamps]
_buckets: dict[str, list[float]] = defaultdict(list)
_lock = Lock()


def _prune(key: str, window_seconds: int, now: float) -> None:
    cutoff = now - window_seconds
    _buckets[key] = [t for t in _buckets[key] if t > cutoff]


def check_rate_limit(key: str, max_attempts: int, window_seconds: int) -> None:
    """Lève 429 si le quota est dépassé. Sinon enregistre une tentative."""
    now = time.time()
    with _lock:
        _prune(key, window_seconds, now)
        if len(_buckets[key]) >= max_attempts:
            retry_after = int(window_seconds - (now - _buckets[key][0])) + 1
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Trop de tentatives. Réessayez plus tard.",
                headers={"Retry-After": str(retry_after)},
            )
        _buckets[key].append(now)


def reset_rate_limit(key: str) -> None:
    """Appelé après un login réussi pour ne pas pénaliser l'utilisateur légitime."""
    with _lock:
        _buckets.pop(key, None)
