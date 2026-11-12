"""Oyun saati: cevrimici modda gercek UTC, tek kisilik cevrimdisi modda sanal saat (sp.advance ile ilerler)."""
from datetime import datetime

_virtual: datetime | None = None


def now() -> datetime:
    return _virtual if _virtual is not None else datetime.utcnow()


def set_virtual(dt: datetime | None) -> None:
    global _virtual
    _virtual = dt


def is_virtual() -> bool:
    return _virtual is not None
