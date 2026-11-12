"""Basit bellek-ici giris hiz siniri (tek surec). Cok sunuculu kurulumda Redis/proxy sinirina gecilir."""
import time
from fastapi import HTTPException, Request
from . import config

_fails: dict[str, list[float]] = {}
_reg: dict[str, list[float]] = {}


def _ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "")
    return (fwd.split(",")[0].strip() if fwd else (request.client.host if request.client else "?"))


def _prune(lst: list[float], now: float, win: float) -> list[float]:
    return [t for t in lst if now - t < win]


def check(request: Request, kind: str) -> str:
    now = time.time()
    win = config.AUTH_RATE["window_s"]
    if kind == "reg":                       # IP basina 15 dk'da 20 kayit
        k = _ip(request)
        lst = _reg[k] = _prune(_reg.get(k, []), now, win)
        if len(lst) >= 20:
            raise HTTPException(429, "too_many_requests")
        lst.append(now)
        return k
    key = f"{_ip(request)}|{kind}"
    lst = _fails[key] = _prune(_fails.get(key, []), now, win)
    if len(lst) >= config.AUTH_RATE["max_fail"]:
        raise HTTPException(429, "too_many_attempts")
    return key


def fail(key: str):
    _fails.setdefault(key, []).append(time.time())


def reset(key: str):
    _fails.pop(key, None)


def clear_all():
    _fails.clear(); _reg.clear()
