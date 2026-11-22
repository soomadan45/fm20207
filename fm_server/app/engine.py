"""Mac motoru (belge bolum 5.2, 14.3). Ayni tohum + ayni girdi = ayni sonuc.
Bir devre = 15 faz; her faz bir takimin topa sahip oldugu bir hamle. Ciktisi 2D oynatici icin olay dosyasidir."""
import random
from dataclasses import dataclass, field
from . import config, rating
from .generator import FOCUS

E = config.ENGINE
OFF_GOAL_P = 0.06          # atilan golun ofsayt nedeniyle iptal olasiligi (penalti haric); gol donusumu 1/(1-p) ile telafi edilir
PITCH_W, PITCH_H = 105.0, 68.0
FORMATION_SLOTS = {
    "4-4-2": [(.04, .5)] + [(.22, y) for y in (.15, .38, .62, .85)] + [(.5, y) for y in (.15, .38, .62, .85)] + [(.75, .35), (.75, .65)],
    "4-3-3": [(.04, .5)] + [(.22, y) for y in (.15, .38, .62, .85)] + [(.5, y) for y in (.25, .5, .75)] + [(.78, .2), (.78, .5), (.78, .8)],
    "3-5-2": [(.04, .5)] + [(.22, y) for y in (.25, .5, .75)] + [(.5, y) for y in (.1, .3, .5, .7, .9)] + [(.75, .35), (.75, .65)],
    "4-5-1": [(.04, .5)] + [(.22, y) for y in (.15, .38, .62, .85)] + [(.5, y) for y in (.1, .3, .5, .7, .9)] + [(.78, .5)],
}
_NFX = {"poss": 1.0, "att": 1.0, "de": 1.0, "opp_att": 1.0, "conv_opp": 1.0, "fat": 1.0}
POS_ORDER = {"GK": 0, "DEF": 1, "MID": 2, "ATT": 3}


@dataclass
class TeamSetup:
    club_id: int
    name: str
    formation: str
    players: list            # 11 oyuncu sozlugu: id, name, position, abilities, personality, traits, condition
    bond_avg: float = 50.0   # kadro ici ortalama ikili bag (bolum 4.2)
    commands: list = field(default_factory=list)
    spirit: float = 50.0
    confidence: float = 50.0
    tact: float = 1.0        # rol, stil ve asinalik birlesik carpani (belge bolum 5.4)
    fx: dict = field(default_factory=dict)   # takim talimatlari etkileri (tactics.team_effects); bos = notr
    ti: dict = field(default_factory=dict)   # ham talimatlar (-1/0/1), 2D konumlar icin


def player_rating(p: dict) -> float:
    ab = p["abilities"]; keys = FOCUS[p["position"]]
    base = sum(ab[k] for k in keys) / len(keys)
    return base * 6.0 * (1 + p.get("bonus", 0.0)) * p.get("role_mult", 1.0) * p.get("instr_mult", 1.0) * (1 - config.FITNESS["fatigue_eff"] * (100 - p.get("condition", 100)) / 100)


def line_ratings(t: TeamSetup) -> dict:
    by = {"GK": [], "DEF": [], "MID": [], "ATT": []}
    for p in t.players:
        by[p["position"]].append(player_rating(p))
    avg = lambda xs: sum(xs) / len(xs) if xs else 50.0
    d, m, a, g = avg(by["DEF"]), avg(by["MID"]), avg(by["ATT"]), avg(by["GK"])
    team = (d + m + a + g) / 4
    m_unit = E["unit_lo"] + E["unit_span"] * t.bond_avg / 100
    m_mid = E["spirit_lo"] + E["spirit_span"] * t.spirit / 100
    m_att = E["conf_lo"] + E["conf_span"] * t.confidence / 100
    tc = t.tact
    return {"att": (0.65 * a + 0.35 * m) * m_unit * m_att * tc,
            "mid": (0.8 * m + 0.1 * a + 0.1 * d) * m_unit * m_mid * tc,
            "de": (0.65 * d + 0.35 * m) * m_unit * tc,
            "gk": (0.5 * g + 0.5 * team) * m_unit * tc}


def slot_positions(formation: str, players: list, attack_right: bool, ball_x: float, ball_y: float, press: float, line: int = 0):
    """22 oyuncu icin kaba konum: formasyon yuvasi + topa dogru kayma (metre)."""
    ordered = sorted(players, key=lambda p: POS_ORDER[p["position"]])
    out = []
    for (sx, sy), p in zip(FORMATION_SLOTS[formation], ordered):
        x = sx * PITCH_W if attack_right else (1 - sx) * PITCH_W
        y = sy * PITCH_H
        if p["position"] in ("DEF", "MID") and line: x += (1 if attack_right else -1) * 0.045 * PITCH_W * line      # savunma hatti yuksek/derin
        if p["position"] != "GK":
            x += press * (ball_x - x); y += press * 0.5 * (ball_y - y)
        out.append([p["id"], round(max(0, min(PITCH_W, x)), 1), round(max(0, min(PITCH_H, y)), 1)])
    return out


def _roster(t: TeamSetup) -> list:
    out = []
    for p in t.players:
        top = sorted(p.get("abilities", {}).items(), key=lambda kv: -kv[1])[:2]
        out.append({"id": p["id"], "name": p["name"], "pos": p["position"], "ovr": round(player_rating(p), 1), "cond": round(p.get("condition", 100)),
                    "traits": list(p.get("traits", []))[:2], "top": [[k, v] for k, v in top]})
    return out


def _mods(t: TeamSetup, state: dict, side: str, minute: int, scored: int, conceded: int):
    """On komutlari ve devre arasi stil: (att_mult, def_mult)."""
    att = de = 1.0
    style = state["style"][side]
    if style == "attack": att *= 1 + E["style_att"]; de *= 1 - E["style_def"]
    if style == "defend": att *= 1 - E["style_def"]; de *= 1 + E["style_att"]
    for c in t.commands:
        cond, act = c["condition"], c["action"]
        on = ((cond == "conceded" and conceded > 0) or (cond == "scored" and scored > 0)
              or (cond == "losing_after_60" and minute >= 60 and scored < conceded)
              or (cond == "winning_after_75" and minute >= 75 and scored > conceded))
        if not on:
            continue
        if act in ("attack", "press_high"): att *= 1 + E["style_att"] / 2; de *= 1 - E["style_def"] / 2
        if act in ("defend", "sit_deep"): att *= 1 - E["style_def"] / 2; de *= 1 + E["style_att"] / 2
    return att, de


def play_half(home: TeamSetup, away: TeamSetup, half: int, seed: int, score=(0, 0), style=None, light: bool = False, ref=None, prior=None) -> dict:
    """Bir devreyi uretir. half = 1 veya 2. style: {'home': 'attack'|'balanced'|'defend', 'away': ...}"""
    rng = random.Random(seed * 10 + half)
    st = {"style": {"home": "balanced", "away": "balanced", **(style or {})}}
    n = E["phases_per_half"]; dur = E["half_seconds"] / n
    hs, as_ = score
    phases = []
    lr = {"home": line_ratings(home), "away": line_ratings(away)}
    teams = {"home": home, "away": away}
    # hakem ve disiplin (belge: Hakem, Disiplin ve Futbol Kurallari): ayri rastgele akis kullanir; ref=None ise hic calismaz (eski sonuclar ayni)
    prior = prior or {}
    yel = {int(k): v for k, v in (prior.get("yellows") or {}).items()}
    reds = list(prior.get("reds") or []); direct = list(prior.get("direct") or []); injd = list(prior.get("injured") or [])
    rm = {"home": 0.9 ** len([p for p in home.players if p["id"] in reds]), "away": 0.9 ** len([p for p in away.players if p["id"] in reds])}
    for i in range(n):
        minute = (0 if half == 1 else 45) + int((i + 0.5) * 3)
        ma = {s: _mods(teams[s], st, s, minute, hs if s == "home" else as_, as_ if s == "home" else hs) for s in ("home", "away")}
        fxs = {s: teams[s].fx or _NFX for s in ("home", "away")}
        mid = {s: lr[s]["mid"] * rm[s] * (E["home_adv"] if s == "home" else 1.0) * fxs[s]["poss"] for s in ("home", "away")}
        p_home = mid["home"] / (mid["home"] + mid["away"])
        att_s = "home" if rng.random() < p_home else "away"
        def_s = "away" if att_s == "home" else "home"
        a_val = lr[att_s]["att"] * rm[att_s] * ma[att_s][0] * (E["home_adv"] if att_s == "home" else 1.0) * fxs[att_s]["att"] * fxs[def_s]["opp_att"]
        d_val = lr[def_s]["de"] * rm[def_s] * ma[def_s][1] * (E["home_adv"] if def_s == "home" else 1.0) * fxs[def_s]["de"]
        pc = min(0.95, 2 * E["c0"] * a_val ** E["k"] / (a_val ** E["k"] + d_val ** E["k"]))
        outcome, scorer = "none", None
        if rng.random() < pc:
            cv = E["conv"] * max(0.6, min(1.5, (a_val / lr[def_s]["gk"]) ** E["gk_exp"])) * fxs[def_s]["conv_opp"] / (1 - OFF_GOAL_P)
            if rng.random() < min(0.9, cv):
                outcome = "goal"
                if att_s == "home": hs += 1
                else: as_ += 1
            else:
                outcome = "save" if rng.random() < 0.6 else "miss"
            shooters = [p for p in teams[att_s].players if p["position"] in ("ATT", "MID") and p["id"] not in reds] or [p for p in teams[att_s].players if p["position"] in ("ATT", "MID")]
            w = [p["abilities"]["shooting"] + (3 if "long_shots" in p["traits"] else 0) + (4 if p["position"] == "ATT" else 0) for p in shooters]
            scorer = rng.choices(shooters, weights=w)[0]
        assist = None; pen = False; dev = []
        if ref is not None:
            dr = random.Random(seed * 977 + half * 31 + i); ks = ref["strict"]
            alive = lambda s: [p for p in teams[s].players if p["id"] not in reds]
            pn = lambda p: {"id": p["id"], "name": p["name"]}
            def book(p, s, direct_red_p, yellow_p):
                if direct_red_p:
                    reds.append(p["id"]); direct.append(p["id"]); rm[s] *= 0.9; dev.append({"type": "red", "side": s, "player": pn(p)})
                elif yellow_p:
                    yel[p["id"]] = yel.get(p["id"], 0) + 1
                    if yel[p["id"]] >= 2: reds.append(p["id"]); rm[s] *= 0.9; dev.append({"type": "second_yellow", "side": s, "player": pn(p)})
                    else: dev.append({"type": "yellow", "side": s, "player": pn(p)})
            if outcome == "none" and dr.random() < 0.010 * ks:           # penalti: savunma ceza sahasinda faul yapti
                dpool = [p for p in alive(def_s) if p["position"] != "GK"]; tpool = [p for p in alive(att_s) if p["position"] != "GK"]
                if dpool and tpool:
                    f = dr.choices(dpool, weights=[1.5 if p["position"] == "DEF" else 0.8 for p in dpool])[0]
                    tk = max(tpool, key=lambda p: p["abilities"]["shooting"] + p["abilities"].get("composure", 10) + dr.random())
                    dev.append({"type": "penalty", "side": att_s, "player": pn(f)})
                    r0 = dr.random(); book(f, def_s, r0 < 0.05 * ks, r0 < (0.05 + 0.35) * ks)
                    conv = max(0.55, min(0.9, 0.72 + 0.012 * (tk["abilities"]["shooting"] + tk["abilities"].get("composure", 10) - 20)))
                    if dr.random() < conv:
                        outcome = "goal"
                        if att_s == "home": hs += 1
                        else: as_ += 1
                    else: outcome = "save" if dr.random() < 0.7 else "miss"
                    scorer = tk; pen = True
            if dr.random() < 0.30 * ks:                                   # faul ve kart
                fs = def_s if dr.random() < 0.8 else att_s
                pool = [p for p in alive(fs) if p["position"] != "GK"]
                if pool:
                    f = dr.choices(pool, weights=[(1.6 if p["position"] in ("DEF", "MID") else 0.8) * (1.4 - 0.04 * p["personality"].get("football_mentality", 10)) for p in pool])[0]
                    dev.append({"type": "foul", "side": fs, "player": pn(f)})
                    r1 = dr.random(); book(f, fs, r1 < 0.025 * ks, r1 < (0.025 + 0.28) * ks)
            ir = random.Random(seed * 551 + half * 23 + i)          # mac ici sakatlik: ayri RNG, sonucu etkilemez; yalniz inj_p > 0 olan (insan kulubu) oyuncular
            for s_ in ("home", "away"):
                for p in teams[s_].players:
                    ip = p.get("inj_p", 0.0)
                    if ip > 0 and p["id"] not in reds and p["id"] not in injd and ir.random() < ip:
                        injd.append(p["id"]); dev.append({"type": "injury", "side": s_, "player": pn(p)})
        disallowed = None
        if outcome == "goal" and not pen and random.Random(seed * 811 + half * 13 + i).random() < OFF_GOAL_P:     # ofsayt golu iptal: skor geri alinir
            disallowed = {"id": scorer["id"], "name": scorer["name"]}; outcome = "none"; scorer = None
            if att_s == "home": hs -= 1
            else: as_ -= 1
        if outcome == "goal" and not pen:                       # ayri RNG: sonucu etkilemez
            ar = random.Random(seed * 131 + half * 17 + i)
            if ar.random() < 0.8:
                cands = [p for p in teams[att_s].players if p["id"] != scorer["id"] and p["position"] != "GK"]
                aw = [p["abilities"].get("passing", 10) + p["abilities"].get("vision", 10) + (4 if p["position"] == "MID" else 0) for p in cands]
                if cands:
                    a = ar.choices(cands, weights=aw)[0]; assist = {"id": a["id"], "name": a["name"]}
        acts, rt = ([], {}) if light else rating.phase_acts(random.Random(seed * 733 + half * 19 + i), teams[att_s].players, teams[def_s].players, reds, outcome, scorer, assist, pen, dev, a_val / max(1e-9, d_val))   # ayri RNG: sonucu etkilemez
        # 2D: top yolu (ev sahibi sag kaleye atakta; 2. yarida yon degisir)
        right = (att_s == "home") == (half == 1)
        gx = PITCH_W if right else 0.0
        bx0 = PITCH_W * (0.35 if right else 0.65) + rng.uniform(-6, 6)
        reach = 0.97 if outcome != "none" else rng.uniform(0.55, 0.8)
        bx1 = bx0 + (gx - bx0) * reach
        by0, by1 = rng.uniform(15, 53), (PITCH_H / 2 + rng.uniform(-5, 5) if outcome != "none" else rng.uniform(10, 58))
        keyframes = []
        for j, f in enumerate(() if light else (0.0, 0.5, 1.0)):    # light: izlenmeyecek mac, 2D kareleri uretme (sonuc ayni)
            bx = bx0 + (bx1 - bx0) * f; by = by0 + (by1 - by0) * f
            keyframes.append({"t": round(i * dur + f * dur, 1), "ball": [round(bx, 1), round(by, 1)],
                              "home": slot_positions(home.formation, [p for p in home.players if p["id"] not in reds] if reds else home.players, half == 1, bx, by, 0.28 if att_s == "home" else 0.12, home.ti.get("line", 0)),
                              "away": slot_positions(away.formation, [p for p in away.players if p["id"] not in reds] if reds else away.players, half != 1, bx, by, 0.28 if att_s == "away" else 0.12, away.ti.get("line", 0))})
        xr = random.Random(seed * 419 + half * 7 + i).random()          # ayri RNG: korner / tac / ofsayt sadece "nasil bitti" etiketi, sonuc ayni
        corner = outcome == "save" and xr < 0.4
        off = outcome == "none" and (disallowed is not None or random.Random(seed * 313 + half * 11 + i).random() < 0.14)
        thr = outcome == "none" and not off and xr < 0.16   # ofsayt: ayri RNG, sadece "atak durdu" nedeni (sonuc/denge ayni)
        phases.append({"i": i, "minute": minute, "possession": att_s, "outcome": outcome, **({"stop": "offside"} if off else ({"stop": "throw_in"} if thr else {})), **({"corner": True} if corner else {}), **({"disallowed": disallowed} if disallowed else {}),
                       "player": {"id": scorer["id"], "name": scorer["name"]} if scorer else None, "assist": assist,
                       "score": [hs, as_], "keyframes": keyframes, **({"disc": dev, "penalty": pen} if ref is not None else {}), **({"acts": acts, "rt": rt} if not light else {})})
    return {**({"referee": ref, "discipline": {"yellows": yel, "reds": reds, "direct": direct, "injured": injd}} if ref is not None else {}),"half": half, "seed": seed, "duration_s": E["half_seconds"], "pitch": [PITCH_W, PITCH_H],
            "home": {"id": home.club_id, "name": home.name, "formation": home.formation, "players": _roster(home)},
            "away": {"id": away.club_id, "name": away.name, "formation": away.formation, "players": _roster(away)},
            "phases": phases, "score_after": [hs, as_], "rating": {"base": rating.BASE, "e": rating.POS_E, "k": rating.POS_K, "end": rating.END}}
