"""Push bildirimleri: Notification satirlarini FCM HTTP v1 ile gonderir (iOS icin FCM, APNs'e kopru olur).
Gonderici soyuttur: FCMSender (gercek) veya DryRunSender (anahtar yokken). Testte sahte gonderici verilir."""
import json, time
from datetime import datetime
import httpx, jwt
from sqlalchemy import select
from sqlalchemy.orm import Session
from . import config, models

SCOPE = "https://www.googleapis.com/auth/firebase.messaging"


def render(kind: str, payload: dict) -> tuple[str, str]:
    """Bildirim metni (Turkce). Istemci data alanindaki kind/match_id ile dogru ekrana gider."""
    if kind == "match_soon":
        return "Maç yaklaşıyor", "Kadro kilidine 15 dakika kaldı. Dizilişini kontrol et."
    if kind == "halftime_window":
        return "Devre arası", "3 dakikan var: taktiğini ve oyuncu değişikliklerini gönder."
    if kind == "result":
        a, b = payload.get("score", [0, 0])
        return "Maç bitti", f"Skor: {a} - {b}"
    if kind == "season_end":
        r = {"promoted": "Yükseldin! 🎉", "relegated": "Küme düştün.", "stayed": "Ligde kaldın.",
             "playoff_up": "Play-off'u kazandın, yükseldin!", "playoff_down": "Play-off'u kaybettin."}.get(payload.get("result"), "Sezon bitti.")
        return "Sezon sona erdi", r
    if kind == "auction_won": return "Transfer tamam", f"Açık artırmayı kazandın: {payload.get('price')} B"
    if kind == "auction_lost": return "Açık artırma", "Teklifin geçilemedi, oyuncu başka kulübe gitti."
    if kind == "auction_failed": return "Açık artırma", "Kazandığın oyuncu için kasan yetmedi veya kadro doluydu."
    if kind == "player_sold": return "Oyuncu satıldı", f"Satış bedeli: {payload.get('price')} B"
    if kind == "youth_released": return "Akademi", f"{payload.get('count')} genç 20 yaşına geldi ve serbest kaldı."
    return "FM 2027", "Yeni bir gelişme var."


class DryRunSender:
    def __init__(self): self.log = []
    def send(self, token: str, title: str, body: str, data: dict) -> str:
        self.log.append((token, title, body, data)); return "ok"


class FCMSender:
    """Servis hesabi ile OAuth2 jetonu alir, FCM v1'e POST eder. Donus: 'ok' | 'invalid_token' | 'error'."""
    def __init__(self, sa_file: str, project_id: str = "", client: httpx.Client | None = None):
        self.sa = json.load(open(sa_file))
        self.project = project_id or self.sa["project_id"]
        self.http = client or httpx.Client(timeout=10)
        self._tok, self._exp = None, 0.0

    def _access_token(self) -> str:
        if self._tok and time.time() < self._exp - 60:
            return self._tok
        now = int(time.time())
        assertion = jwt.encode({"iss": self.sa["client_email"], "scope": SCOPE, "aud": self.sa["token_uri"],
                                "iat": now, "exp": now + 3600}, self.sa["private_key"], algorithm="RS256")
        r = self.http.post(self.sa["token_uri"], data={"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": assertion})
        r.raise_for_status()
        j = r.json(); self._tok = j["access_token"]; self._exp = now + int(j.get("expires_in", 3600))
        return self._tok

    def send(self, token: str, title: str, body: str, data: dict) -> str:
        msg = {"message": {"token": token, "notification": {"title": title, "body": body},
                           "data": {k: str(v) for k, v in data.items()},
                           "android": {"priority": "HIGH", "notification": {"channel_id": "match"}}}}
        try:
            r = self.http.post(f"https://fcm.googleapis.com/v1/projects/{self.project}/messages:send", json=msg,
                               headers={"Authorization": "Bearer " + self._access_token()})
        except httpx.HTTPError:
            return "error"
        if r.status_code == 200: return "ok"
        if r.status_code == 404 or (r.status_code == 400 and "INVALID_ARGUMENT" in r.text) or "UNREGISTERED" in r.text:
            return "invalid_token"
        return "error"


_sender = None
def default_sender():
    global _sender
    if _sender is None:
        _sender = FCMSender(config.FCM_SERVICE_ACCOUNT_FILE, config.FCM_PROJECT_ID) if config.FCM_SERVICE_ACCOUNT_FILE else DryRunSender()
    return _sender


def send_pending(db: Session, sender=None, limit: int = 200) -> dict:
    """Gonderilmemis bildirimleri cihazlara yollar. Gecersiz jetonlar silinir; gecici hatada satir sent=False kalir (sonraki tick dener)."""
    sender = sender or default_sender()
    rows = db.scalars(select(models.Notification).where(models.Notification.sent == False)  # noqa: E712
                      .order_by(models.Notification.id).limit(limit)).all()
    stats = {"sent": 0, "no_device": 0, "removed_tokens": 0, "retry": 0}
    for n in rows:
        toks = db.scalars(select(models.DeviceToken).where(models.DeviceToken.user_id == n.user_id)).all()
        if not toks:
            n.sent = True; stats["no_device"] += 1; continue
        title, body = render(n.kind, n.payload)
        data = {"kind": n.kind, **{k: v for k, v in n.payload.items() if isinstance(v, (str, int))}}
        failed = False
        for t in toks:
            res = sender.send(t.token, title, body, data)
            if res == "invalid_token": db.delete(t); stats["removed_tokens"] += 1
            elif res == "error": failed = True
        if failed: stats["retry"] += 1
        else: n.sent = True; stats["sent"] += 1
    db.commit()
    return stats
