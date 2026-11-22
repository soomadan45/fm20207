from test_offline import sp, new_game   # noqa
from app import eventstream


def test_event_stream_protocol(sp):
    h = new_game(sp)
    mid = sp.post("/sp/advance", headers=h).json()["match_id"]
    assert sp.get(f"/matches/{mid}/event-stream", headers=h).status_code in (200, 404)
    sp.post("/sp/advance", headers=h)                                                    # devre arası
    r1 = sp.get(f"/matches/{mid}/event-stream", headers=h).json()
    ev1 = r1["events"]
    assert ev1[0]["type"] == "kickoff" and ev1[-1]["type"] == "halftime" and r1["status"] == "halftime"
    assert not any(e["type"] == "fulltime" for e in ev1)
    sp.post("/sp/advance", headers=h)                                                    # maç sonu
    r = sp.get(f"/matches/{mid}/event-stream", headers=h).json(); ev = r["events"]
    assert ev[-1]["type"] == "fulltime" and r["status"] == "finished"
    seqs = [e["seq"] for e in ev]; assert seqs == list(range(1, len(ev) + 1))             # tekil + ardışık
    ts = [e["t"] for e in ev]; assert ts == sorted(ts)                                    # zaman damgalı ve sıralı
    assert ev[:len(ev1) - 1] == ev1[:-1]                                                  # ilk yarı akışı sonradan değişmez (halftime hariç sonrası eklenir)
    assert all(e["type"] in eventstream.TYPES and e["type"] not in eventstream.NOT_PRODUCED for e in ev)
    goals = [e for e in ev if e["type"] == "goal"]
    assert [g["score"] for g in goals] == sorted([g["score"] for g in goals])             # skor geri gitmez
    if goals: assert goals[-1]["score"] == ev[-1]["score"] or sum(ev[-1]["score"]) >= sum(goals[-1]["score"])
    for e in ev:                                                                          # her şutun hemen ardında sonucu var
        if e["type"] == "shot": assert ev[e["seq"]]["type"] in ("goal", "save", "miss")
    # yeniden bağlanma: after=k sadece kalanı döner; tekrar yok
    k = len(ev) // 2
    rest = sp.get(f"/matches/{mid}/event-stream?after={k}", headers=h).json()["events"]
    assert rest == ev[k:] and (not rest or rest[0]["seq"] == k + 1)
    assert sp.get(f"/matches/{mid}/event-stream?after={len(ev)}", headers=h).json()["events"] == []
    assert sp.get(f"/matches/{mid}/event-stream", headers=h).json()["events"] == ev      # deterministik
    assert sp.get(f"/matches/{mid}/event-stream?after=-1", headers=h).status_code == 404
    assert sp.get("/matches/999999/event-stream", headers=h).status_code == 404
