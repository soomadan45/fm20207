import json
import httpx
from fastapi.testclient import TestClient
from app import push, models
from app.main import app
from app.db import Base, engine, SessionLocal
from sqlalchemy import select


class Fake:
    def __init__(self, res="ok"): self.res, self.calls = res, []
    def send(self, token, title, body, data): self.calls.append((token, title, body, data)); return self.res


def setup_user(c):
    Base.metadata.drop_all(engine); Base.metadata.create_all(engine)
    t = c.post("/auth/register", json={"email": "p@x.com", "password": "sifre12345"}).json()["token"]
    return {"Authorization": "Bearer " + t}


def test_register_and_send_and_cleanup():
    with TestClient(app) as c:
        h = setup_user(c)
        assert c.post("/me/device", json={"token": "tok-1234567890", "platform": "android"}, headers=h).status_code == 200
        c.post("/me/device", json={"token": "tok-1234567890", "platform": "android"}, headers=h)  # idempotent
        with SessionLocal() as db:
            uid = db.scalars(select(models.User)).first().id
            db.add(models.Notification(user_id=uid, kind="result", payload={"match_id": 5, "score": [2, 1]})); db.commit()
            f = Fake(); st = push.send_pending(db, f)
            assert st["sent"] == 1 and f.calls[0][1] == "Maç bitti" and "2 - 1" in f.calls[0][2] and f.calls[0][3]["match_id"] == "5" or f.calls[0][3]["match_id"] == 5
            assert push.send_pending(db, f)["sent"] == 0            # tekrar gonderilmez
            db.add(models.Notification(user_id=uid, kind="halftime_window", payload={"match_id": 5})); db.commit()
            st = push.send_pending(db, Fake("invalid_token"))
            assert st["removed_tokens"] == 1 and db.scalars(select(models.DeviceToken)).first() is None
            db.add(models.Notification(user_id=uid, kind="match_soon", payload={})); db.commit()
            assert push.send_pending(db, Fake())["no_device"] == 1   # cihaz yok -> islendi sayilir


def test_transient_error_retries():
    with TestClient(app) as c:
        h = setup_user(c); c.post("/me/device", json={"token": "tok-abcdefghij"}, headers=h)
        with SessionLocal() as db:
            uid = db.scalars(select(models.User)).first().id
            db.add(models.Notification(user_id=uid, kind="result", payload={"score": [0, 0]})); db.commit()
            assert push.send_pending(db, Fake("error"))["retry"] == 1
            assert push.send_pending(db, Fake("ok"))["sent"] == 1


def test_fcm_sender_http(tmp_path):
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives import serialization
    key = rsa.generate_private_key(65537, 2048).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
    sa = tmp_path / "sa.json"
    sa.write_text(json.dumps({"project_id": "demo", "client_email": "a@demo.iam", "private_key": key, "token_uri": "https://oauth2.test/token"}))
    seen = []
    def handler(req: httpx.Request):
        seen.append(req)
        if "oauth2" in str(req.url): return httpx.Response(200, json={"access_token": "AT", "expires_in": 3600})
        body = json.loads(req.content)
        assert req.headers["authorization"] == "Bearer AT" and body["message"]["token"] == "T1"
        return httpx.Response(404, json={"error": {"status": "NOT_FOUND", "details": [{"errorCode": "UNREGISTERED"}]}}) if body["message"]["token"] == "T1" and len(seen) > 4 else httpx.Response(200, json={"name": "x"})
    s = push.FCMSender(str(sa), client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert s.send("T1", "a", "b", {"kind": "result", "match_id": 3}) == "ok"
    assert len([r for r in seen if "oauth2" in str(r.url)]) == 1       # jeton onbellekte
    s.send("T1", "a", "b", {}); s.send("T1", "a", "b", {})
    assert s.send("T1", "a", "b", {}) == "invalid_token"
