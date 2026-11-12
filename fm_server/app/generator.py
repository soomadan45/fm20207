"""Oyuncu ve kadro uretici (belge bolum 3). Ayni tohumla ayni kadro."""
import random

TECH = ["passing", "ball_control", "shooting", "crossing", "tackling", "heading"]
MENTAL = ["positioning", "decision", "vision", "teamwork", "composure"]
PHYS = ["pace", "stamina", "strength", "agility"]
GK_ATTRS = ["reflexes", "aerial", "distribution"]
PERSONALITY = ["leadership", "agreeableness", "selfishness", "loyalty", "football_mentality"]
TRAITS = ["long_shots", "cuts_inside", "runs_in_behind", "dribbles_a_lot",
          "long_passes", "hard_tackler", "presses", "set_piece_threat"]

# Pozisyona gore yetenek agirliklari: oyuncunun guclu oldugu ozellikler
FOCUS = {
    "GK": GK_ATTRS + ["positioning", "decision", "composure"],
    "DEF": ["tackling", "heading", "positioning", "strength", "decision"],
    "MID": ["passing", "vision", "teamwork", "stamina", "ball_control"],
    "ATT": ["shooting", "pace", "composure", "ball_control", "agility"],
}
FIRST = ["Ali", "Mehmet", "Emre", "Burak", "Can", "Kerem", "Arda", "Eren", "Yusuf", "Mert",
         "Luca", "Noah", "Ethan", "Jack", "Leo", "Oscar", "Hugo", "Marco", "Pablo", "Ivan"]
LAST = ["Yilmaz", "Demir", "Kaya", "Sahin", "Celik", "Arslan", "Koc", "Aydin", "Ozturk", "Polat",
        "Smith", "Jones", "Brown", "Rossi", "Silva", "Novak", "Meyer", "Costa", "Ivanov", "Santos"]


def make_player(rng: random.Random, position: str, level_power: float = 60.0) -> dict:
    """level_power ~ ortalama takim gucu (60 = lig ortalamasi). 1-20 olcegine cevrilir."""
    base = max(3.0, min(17.0, level_power / 60.0 * 10.0 + rng.gauss(0, 1.2)))
    age = rng.randint(17, 35)
    abilities = {}
    for name in TECH + MENTAL + PHYS:
        v = base + rng.gauss(0, 2.0) + (2.5 if name in FOCUS[position] else -1.0)
        abilities[name] = int(max(1, min(20, round(v))))
    if position == "GK":
        for name in GK_ATTRS:
            abilities[name] = int(max(1, min(20, round(base + 2.5 + rng.gauss(0, 2.0)))))
    else:
        for name in GK_ATTRS:
            abilities[name] = int(max(1, min(4, round(rng.gauss(2, 1)))))
    personality = {p: int(max(1, min(20, round(rng.gauss(10, 4))))) for p in PERSONALITY}
    ceiling = int(min(20, max(abilities_avg(abilities), round(base + rng.randint(0, 4) + (24 - age) * 0.15))))
    return {
        "name": f"{rng.choice(FIRST)} {rng.choice(LAST)}",
        "age": age, "position": position,
        "abilities": abilities, "personality": personality,
        "potential": ceiling,
        "traits": rng.sample(TRAITS, k=rng.choice([0, 0, 1, 1, 2, 3])),
    }


def abilities_avg(ab: dict) -> float:
    return sum(ab.values()) / len(ab)


def make_squad(seed: int, squad_spec: dict, level_power: float = 60.0) -> list[dict]:
    rng = random.Random(seed)
    squad = []
    for pos, count in squad_spec.items():
        for _ in range(count):
            squad.append(make_player(rng, pos, level_power))
    return squad
