import os, sys
os.environ.setdefault("FM_DATABASE_URL", "sqlite://")
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))


import pytest


@pytest.fixture(autouse=True)
def _reset_ratelimit():
    from app import ratelimit
    ratelimit.clear_all()
    yield


@pytest.fixture(autouse=True)
def _no_new_account_wait(monkeypatch, request):
    from app import config
    if "new_account" not in request.node.name:
        monkeypatch.setattr(config, "NEW_ACCOUNT_TRADE_HOURS", 0)
    yield
