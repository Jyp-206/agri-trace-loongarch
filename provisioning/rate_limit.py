"""In-memory rate limiting for the provisioning API. Stdlib only."""
from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

_PER_IP_LIMIT = 5
_PER_IP_WINDOW = 600  # 10 minutes
_GLOBAL_LIMIT = 60
_GLOBAL_WINDOW = 600

_lock = threading.Lock()
_per_ip: dict[str, deque] = defaultdict(deque)
_global: deque = deque()


def _prune(dq: deque, window: int, now: float) -> None:
    while dq and dq[0] <= now - window:
        dq.popleft()


def check_rate_limit(client_ip: str) -> bool:
    """Return True if allowed, False if rate-limited."""
    now = time.time()
    with _lock:
        _prune(_global, _GLOBAL_WINDOW, now)
        if len(_global) >= _GLOBAL_LIMIT:
            return False
        ip_dq = _per_ip[client_ip]
        _prune(ip_dq, _PER_IP_WINDOW, now)
        if len(ip_dq) >= _PER_IP_LIMIT:
            return False
        ip_dq.append(now)
        _global.append(now)
        return True
