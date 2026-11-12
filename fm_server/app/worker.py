"""Surekli calisan zamanlayici sureci: python -m app.worker  (30 saniyede bir tick)."""
import time
from datetime import datetime
from .db import SessionLocal, Base, engine
from . import scheduler, push

if __name__ == "__main__":
    Base.metadata.create_all(engine)
    while True:
        with SessionLocal() as db:
            stats = scheduler.tick(db, datetime.utcnow())
            if any(stats.values()):
                print(datetime.utcnow().isoformat(), stats, flush=True)
            ps = push.send_pending(db)
            if ps['sent'] or ps['removed_tokens'] or ps['retry']:
                print('push', ps, flush=True)
        time.sleep(30)
