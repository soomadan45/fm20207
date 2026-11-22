"""Maç olay akışı (3B/2B/Unity için ortak, motordan bağımsız protokol) — Aşama A.
Sunucunun mevcut yarı olaylarından (phases) DETERMINİSTİK, sıralı, tekil `seq` numaralı bir akış türetir.
Simülasyonu değiştirmez; yalnız okur. Aynı maç için her çağrıda aynı seq/içerik döner → yeniden bağlanan istemci
`after=<son seq>` ile kaldığı yerden devam eder, aynı olay iki kez oynatılmaz.
Üretilmeyen (henüz simülasyonda olmayan) olaylar: ofsayt, korner, taç, oyuncu değişikliği — şemada tür olarak ayrılmıştır."""
SCHEMA = 1
TYPES = ["kickoff", "attack", "foul", "yellow", "second_yellow", "red", "penalty", "injury", "shot", "goal", "save", "miss", "halftime", "fulltime",
         "offside", "corner", "throw_in", "substitution"]          # son: simülasyon üretmiyor (şema ayrılmış)
NOT_PRODUCED = ["substitution"]


def build(halves: dict, status: str) -> list:
    """halves: {1: ev1, 2: ev2} (mevcut olanlar). status: Match.status. Çıktı: seq'e göre sıralı olay listesi."""
    out = []

    def add(t, half, minute, typ, **kw):
        out.append({"seq": len(out) + 1, "t": round(t, 2), "half": half, "minute": minute, "type": typ, **kw})

    add(0.0, 1, 0, "kickoff")
    for half in (1, 2):
        ev = halves.get(half)
        if not ev:
            break
        dur = float(ev["duration_s"]); ph = ev["phases"]; n = max(1, len(ph)); s = dur / n; base = (half - 1) * dur
        if half == 2:
            add(base, 2, 45, "kickoff")
        for p in ph:
            t0 = base + p["i"] * s; side = p["possession"]; m = p["minute"]
            add(t0, half, m, "attack", side=side, phase=p["i"])
            for k, d in enumerate(p.get("disc") or []):
                add(t0 + .2 * s, half, m, d["type"], side=d["side"], player=d.get("player"), phase=p["i"])
            if p.get("stop") == "throw_in":
                add(t0 + .6 * s, half, m, "throw_in", side=("away" if p["possession"] == "home" else "home"), phase=p["i"])
            if p.get("stop") == "offside":
                add(t0 + .6 * s, half, m, "offside", side=p["possession"], phase=p["i"], **({"disallowed": True, "player": p["disallowed"]} if p.get("disallowed") else {}))
            if p["outcome"] != "none":
                pl = p.get("player"); pen = bool(p.get("penalty"))
                add(t0 + .7 * s, half, m, "shot", side=side, player=pl, penalty=pen, phase=p["i"])
                res = {"goal": "goal", "save": "save", "miss": "miss"}[p["outcome"]]
                kw = dict(side=side, player=pl, phase=p["i"])
                if res == "goal": kw.update(assist=p.get("assist"), score=p["score"])
                add(t0 + .75 * s, half, m, res, **kw)
                if p.get("corner"): add(t0 + .8 * s, half, m, "corner", side=side, phase=p["i"])
        if half == 1 and (halves.get(2) or status in ("halftime", "finished")):
            add(base + dur, 1, 45, "halftime")
    if status == "finished" and halves.get(2):
        add(2 * float(halves[2]["duration_s"]), 2, 90, "fulltime", score=halves[2]["score_after"])
    return out


def after(events: list, seq: int) -> list:
    return [e for e in events if e["seq"] > seq]
