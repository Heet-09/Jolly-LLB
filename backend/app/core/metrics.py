"""In-process request metrics (per worker, reset on restart). Cheap and dependency-free;
for multi-worker/long-term data use the DB-backed chat_events table or Prometheus."""
import threading
import time
from collections import defaultdict, deque

from starlette.requests import Request

START_TIME = time.time()
_lock = threading.Lock()
_routes: dict[str, dict] = defaultdict(
    lambda: {"count": 0, "errors": 0, "total_ms": 0.0, "durations": deque(maxlen=500)}
)
_status: dict[str, int] = defaultdict(int)
_recent_errors: deque = deque(maxlen=50)
_per_minute: dict[int, list] = {}  # minute bucket -> [requests, errors]


def record(method: str, path: str, status: int, ms: float, request_id_error: str | None = None) -> None:
    key = f"{method} {path}"
    minute = int(time.time() // 60)
    with _lock:
        r = _routes[key]
        r["count"] += 1
        r["total_ms"] += ms
        r["durations"].append(ms)
        _status[f"{status // 100}xx"] += 1
        b = _per_minute.setdefault(minute, [0, 0])
        b[0] += 1
        if status >= 500:
            r["errors"] += 1
            b[1] += 1
            _recent_errors.appendleft(
                {"ts": time.time(), "route": key, "status": status, "ms": round(ms, 1),
                 "error": request_id_error}
            )
        for old in [m for m in _per_minute if m < minute - 60]:
            del _per_minute[old]


def _pct(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    return s[min(len(s) - 1, int(len(s) * p))]


def snapshot() -> dict:
    with _lock:
        routes = [
            {
                "route": k, "count": v["count"], "errors": v["errors"],
                "avg_ms": round(v["total_ms"] / v["count"], 1) if v["count"] else 0,
                "p95_ms": round(_pct(list(v["durations"]), 0.95), 1),
            }
            for k, v in _routes.items()
        ]
        now = int(time.time() // 60)
        series = [
            {"minute": m, "requests": _per_minute.get(m, [0, 0])[0], "errors": _per_minute.get(m, [0, 0])[1]}
            for m in range(now - 29, now + 1)
        ]
        return {
            "uptime_s": round(time.time() - START_TIME),
            "total_requests": sum(v["count"] for v in _routes.values()),
            "status_classes": dict(_status),
            "routes": sorted(routes, key=lambda r: r["count"], reverse=True),
            "per_minute": series,
            "recent_errors": list(_recent_errors),
        }


async def metrics_middleware(request: Request, call_next):
    start = time.perf_counter()
    status, err = 500, None
    try:
        response = await call_next(request)
        status = response.status_code
        return response
    except Exception as e:  # unhandled errors are turned into 500 by the handler; still count them
        err = f"{type(e).__name__}: {e}"
        raise
    finally:
        route = request.scope.get("route")
        path = getattr(route, "path", None)
        # Skip static files and the admin API's own polling so they don't drown real traffic.
        if path and not path.startswith("/admin"):
            record(request.method, path, status, (time.perf_counter() - start) * 1000, err)
