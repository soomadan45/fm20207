"""Roller, takim stili, taktik asinaligi ve oyuncu talimatlari (belge bolum 5.4)."""
from . import config

T = config.TACT

ROLE_ATTRS = {
    "goalkeeper": {"reflexes": 3, "aerial": 2, "positioning": 2, "composure": 1},
    "sweeper_keeper": {"distribution": 3, "reflexes": 2, "decision": 2, "pace": 1},
    "stopper": {"tackling": 3, "heading": 2, "positioning": 2, "strength": 2},
    "ball_playing_defender": {"tackling": 2, "passing": 3, "decision": 2, "positioning": 2},
    "fullback": {"tackling": 2, "stamina": 2, "positioning": 2, "crossing": 1},
    "wingback": {"pace": 2, "crossing": 3, "stamina": 2, "agility": 1},
    "anchor": {"tackling": 3, "positioning": 3, "stamina": 2, "teamwork": 2},
    "box_to_box": {"stamina": 3, "passing": 2, "tackling": 2, "teamwork": 2},
    "playmaker": {"passing": 3, "vision": 3, "decision": 2, "ball_control": 2},
    "winger": {"pace": 3, "crossing": 3, "agility": 2, "ball_control": 2},
    "poacher": {"shooting": 4, "positioning": 2, "composure": 2, "pace": 1},
    "target_man": {"strength": 3, "heading": 3, "shooting": 2, "positioning": 1},
    "false_nine": {"vision": 2, "passing": 2, "ball_control": 3, "shooting": 2},
    "inside_forward": {"pace": 3, "shooting": 3, "agility": 2, "ball_control": 2},
}
DEFAULT_ROLE = {"GK": "goalkeeper", "DEF": "stopper", "MID": "box_to_box", "ATT": "poacher"}
STYLES = {
    "pressing": ["stamina", "pace", "teamwork"],
    "possession": ["passing", "ball_control", "vision"],
    "counter": ["pace", "shooting", "decision"],
    "defensive": ["tackling", "positioning", "strength"],
}
INSTRUCTIONS = ("balanced", "attack", "defend", "press")


def role_fit(abilities: dict, role: str) -> float:
    """R: anahtar ozelliklerin agirlikli ortalamasi, 0-100."""
    w = ROLE_ATTRS[role]
    return 100.0 * sum(abilities[k] * x for k, x in w.items()) / (20.0 * sum(w.values()))


def role_mult(R: float) -> float:
    f = max(0.0, min(1.0, (R - T["role_lo"]) / (T["role_hi"] - T["role_lo"])))
    return T["role_min"] + (T["role_max"] - T["role_min"]) * f


def best_role(position: str, abilities: dict, valid: set) -> str:
    return max(valid, key=lambda r: role_fit(abilities, r))


def style_fit(players: list[dict], style: str) -> float:
    """S: ilk 11'in stilin aradigi ozelliklerinin ortalamasi / 20 (0-100)."""
    keys = STYLES[style]
    field = [p for p in players if p["position"] != "GK"] or players
    return 100.0 * sum(p["abilities"][k] for p in field for k in keys) / (20.0 * len(keys) * len(field))


def instr_mult(instr: str, position: str) -> float:
    up, dn = 1 + T["instr_up"], 1 - T["instr_down"]
    if instr == "attack": return up if position in ("MID", "ATT") else dn if position == "DEF" else 1.0
    if instr == "defend": return up if position in ("DEF",) else 1.0 + T["instr_up"] / 2 if position == "MID" else dn if position == "ATT" else 1.0
    if instr == "press": return 1 + T["instr_down"] if position != "GK" else 1.0
    return 1.0


def team_mult(S: float, familiarity: float) -> float:
    m = (T["style_lo"] + T["style_span"] * S / 100) * (T["fam_lo"] + T["fam_span"] * familiarity / 100)
    return max(T["total_min"], min(T["total_max"], m))


def apply_lock(club, formation: str, style: str):
    """Maca kilit aninda: taktik degistiyse asinalik duser; ilk kez ise anahtar yazilir."""
    key = f"{formation}|{style}"
    if club.tactic_key and club.tactic_key != key:
        old_f, old_s = club.tactic_key.split("|")
        if old_s != style: club.familiarity *= T["fam_style_change"]
        if old_f != formation: club.familiarity *= T["fam_formation_change"]
    club.tactic_key = key


def gain_familiarity(club):
    club.familiarity = min(100.0, club.familiarity + (100.0 - club.familiarity) * T["fam_rate"])
