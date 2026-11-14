"""Oyuncu basina mac puani (v2.5).
Motor her fazda ayri bir rastgele akisla (sonucu etkilemez) oyuncu hareketlerini uretir: pas, anahtar pas, calim,
top kapma, araya girme, uzaklastirma, sut, kurtaris, gol/asist, disiplin. Her hareketin mevkiye gore ham puan etkisi
vardir. Adil puan icin ham toplam, mevkinin beklenen ham toplamindan cikarilip mevkinin sapmasina bolunur
(z-puani): ortalama oyuncu her mevkide ~BASE alir, iyi/kotu gun her mevkide ayni olcude yansir."""
import random

BASE = 6.6
# mevki -> (faz basina beklenen ham puan, olcek). tools/calibrate_ratings.py ile uretilir.
POS_E = {"GK": 0.0246, "DEF": 0.0171, "MID": 0.0274, "ATT": 0.0235}
POS_K = {"GK": 1.11, "DEF": 1.38, "MID": 0.98, "ATT": 0.98}
END = {"win": 0.25, "loss": -0.25, "cs": {"GK": 0.5, "DEF": 0.35, "MID": 0.1, "ATT": 0.0}}

RAW = {
    "p+": {"GK": .010, "DEF": .018, "MID": .022, "ATT": .020},
    "p-": {"GK": -.030, "DEF": -.050, "MID": -.035, "ATT": -.030},
    "kp": {"GK": .25, "DEF": .25, "MID": .25, "ATT": .25},
    "as": {"GK": .70, "DEF": .70, "MID": .70, "ATT": .70},
    "g": {"GK": 1.5, "DEF": 1.2, "MID": 1.1, "ATT": 1.0},
    "sh+": {"GK": .12, "DEF": .12, "MID": .12, "ATT": .12},
    "sh-": {"GK": -.05, "DEF": -.05, "MID": -.05, "ATT": -.05},
    "dr+": {"GK": .12, "DEF": .12, "MID": .12, "ATT": .12},
    "dr-": {"GK": -.08, "DEF": -.12, "MID": -.08, "ATT": -.08},
    "tk": {"GK": .10, "DEF": .16, "MID": .15, "ATT": .20},
    "ic": {"GK": .10, "DEF": .12, "MID": .12, "ATT": .15},
    "cl": {"GK": .08, "DEF": .10, "MID": .08, "ATT": .05},
    "sv": {"GK": .30, "DEF": .15, "MID": .15, "ATT": .15},
    "svp": {"GK": .70, "DEF": .70, "MID": .70, "ATT": .70},
    "conc": {"GK": -.30, "DEF": -.12, "MID": -.04, "ATT": -.02},
    "tg": {"GK": .04, "DEF": .04, "MID": .04, "ATT": .04},
    "foul": {"GK": -.08, "DEF": -.08, "MID": -.08, "ATT": -.08},
    "yellow": {"GK": -.35, "DEF": -.35, "MID": -.35, "ATT": -.35},
    "second_yellow": {"GK": -.8, "DEF": -.8, "MID": -.8, "ATT": -.8},
    "red": {"GK": -1.8, "DEF": -1.8, "MID": -1.8, "ATT": -1.8},
    "penalty": {"GK": -.5, "DEF": -.5, "MID": -.5, "ATT": -.5},
    "penm": {"GK": -.5, "DEF": -.5, "MID": -.5, "ATT": -.5},
}
STAT_OF = {"p+": "pass_ok", "p-": "pass_fail", "kp": "key_pass", "as": "assist", "g": "goal", "sh+": "shot_on", "sh-": "shot_off",
           "dr+": "dribble_ok", "dr-": "dribble_fail", "tk": "tackle", "ic": "intercept", "cl": "clear", "sv": "save", "svp": "save",
           "yellow": "yellow", "second_yellow": "red", "red": "red", "foul": "foul"}


def _clamp(x, lo, hi): return max(lo, min(hi, x))


def _pick(r, ps, wf):
    ws = [max(0.01, wf(p)) ** 1.5 for p in ps]
    return r.choices(ps, weights=ws)[0]


def _ab(p, k): return p["abilities"].get(k, 10)


def phase_acts(r: random.Random, A: list, D: list, reds, outcome, scorer, assist, pen, dev, ratio):
    """Bir faz icin hareket listesi [[oyuncu_id, kod], ...] ve ham puan etkileri {oyuncu_id: delta}."""
    a = [p for p in A if p["id"] not in reds]; d = [p for p in D if p["id"] not in reds]
    pos = {p["id"]: p["position"] for p in A + D}
    acts, rt = [], {}
    def add(p_or_id, code):
        pid = p_or_id["id"] if isinstance(p_or_id, dict) else p_or_id
        if pid not in pos: return
        acts.append([pid, code]); rt[pid] = round(rt.get(pid, 0.0) + RAW[code][pos[pid]], 3)
    if not a or not d: return acts, rt
    PW = {"GK": 0.15, "DEF": 2.0, "MID": 4.0, "ATT": 2.0}
    ratio = _clamp(ratio, 0.6, 1.6)
    for k in range(r.randint(3, 6)):
        gk = next((p for p in a if p["position"] == "GK"), None)
        passer = gk if (k == 0 and gk and r.random() < 0.12) else _pick(r, a, lambda p: PW[p["position"]] * (_ab(p, "passing") + 0.5 * _ab(p, "vision")))
        ps = _clamp(0.64 + 0.024 * (_ab(passer, "passing") - 10) + 0.010 * (_ab(passer, "vision") - 10) + 0.05 * (ratio - 1), 0.45, 0.95)
        if r.random() < ps: add(passer, "p+")
        else:
            add(passer, "p-")
            add(_pick(r, d, lambda p: {"DEF": 3, "MID": 3, "ATT": 1, "GK": 0.2}[p["position"]] * (_ab(p, "positioning") + _ab(p, "decision"))), "ic")
    if r.random() < 0.55:
        DW = {"GK": 0.0, "DEF": 0.6, "MID": 2.0, "ATT": 3.0}
        dr = _pick(r, a, lambda p: DW[p["position"]] * (_ab(p, "ball_control") + _ab(p, "agility")))
        ps = _clamp(0.52 + 0.032 * (_ab(dr, "ball_control") - 10) + 0.016 * (_ab(dr, "agility") - 10) + 0.06 * (ratio - 1), 0.3, 0.85)
        if r.random() < ps: add(dr, "dr+")
        else:
            add(dr, "dr-")
            add(_pick(r, d, lambda p: {"DEF": 3, "MID": 2.5, "ATT": 0.7, "GK": 0}[p["position"]] * (_ab(p, "tackling") + 0.5 * _ab(p, "positioning"))), "tk")
    gkd = next((p for p in d if p["position"] == "GK"), None)
    if outcome != "none" and scorer:
        if outcome == "goal":
            add(scorer, "g")
            if assist: add(assist["id"], "as")
            for p in d: add(p, "conc")
            for p in a: add(p, "tg")
        else:
            add(scorer, "sh+" if outcome == "save" else "sh-")
            if pen: add(scorer, "penm")
            if outcome == "save" and gkd: add(gkd, "svp" if pen else "sv")
        if outcome != "goal" and not pen and r.random() < 0.7:
            cands = [p for p in a if p["id"] != scorer["id"] and p["position"] != "GK"]
            if cands: add(_pick(r, cands, lambda p: _ab(p, "passing") + _ab(p, "vision") + (4 if p["position"] == "MID" else 0)), "kp")
    elif outcome == "none":
        c = r.random()
        if c < 0.45: add(_pick(r, d, lambda p: {"DEF": 3, "MID": 2.5, "ATT": 0.7, "GK": 0}[p["position"]] * (_ab(p, "tackling") + 0.5 * _ab(p, "positioning"))), "tk")
        elif c < 0.75: add(_pick(r, d, lambda p: {"DEF": 3, "MID": 3, "ATT": 1, "GK": 0.2}[p["position"]] * (_ab(p, "positioning") + _ab(p, "decision"))), "ic")
        else: add(_pick(r, d, lambda p: {"DEF": 4, "MID": 1, "ATT": 0.2, "GK": 0.8}[p["position"]] * (_ab(p, "heading") + _ab(p, "positioning"))), "cl")
    for x in dev or []:
        if x["type"] in ("foul", "yellow", "second_yellow", "red", "penalty"): add(x["player"]["id"], x["type"])
    return acts, rt


def value(pos: str, raw: float, phases: int) -> float:
    return BASE + POS_K[pos] * (raw - POS_E[pos] * phases)


def end_bonus(pos: str, goals_for: int, goals_against: int) -> float:
    b = END["win"] if goals_for > goals_against else END["loss"] if goals_for < goals_against else 0.0
    b += END["cs"][pos] if goals_against == 0 else -0.3 * END["cs"][pos]   # beklenen deger ~0: mevkiler arasi adil
    return b


def clamp_round(v: float) -> float:
    return round(_clamp(v, 3.0, 10.0), 1)


def rate_match(evs: list, home_goals: int, away_goals: int) -> dict:
    """Bitmis mac icin {oyuncu_id: {'side','pos','rating','stats'}}; evs = [yari1, yari2] olay sozlukleri."""
    out = {}
    for ev in evs:
        if not ev: continue
        n = len(ev["phases"])
        for side in ("home", "away"):
            for p in ev[side]["players"]:
                o = out.setdefault(p["id"], {"side": side, "pos": p["pos"], "name": p["name"], "raw": 0.0, "ph": 0, "stats": {}})
                o["ph"] += n
        for ph in ev["phases"]:
            for pid, dv in (ph.get("rt") or {}).items():
                if int(pid) in out: out[int(pid)]["raw"] += dv
            for pid, code in ph.get("acts") or []:
                o = out.get(pid)
                if o and code in STAT_OF: o["stats"][STAT_OF[code]] = o["stats"].get(STAT_OF[code], 0) + 1
    for pid, o in out.items():
        gf, ga = (home_goals, away_goals) if o["side"] == "home" else (away_goals, home_goals)
        o["rating"] = clamp_round(value(o["pos"], o["raw"], o["ph"]) + end_bonus(o["pos"], gf, ga) * min(1.0, o["ph"] / 30))
    return out
