"""Oyuncu görünüm veritabanı: (id, ad, yaş)tan deterministik özellikler + yapay zekâ görsel istemi.
Algoritma istemcideki lookOf() ile birebir aynıdır (testle doğrulanır); tablo `player_looks` bu özellikleri,
varsa üretilmiş fotoğraf adresini (photo) ve istemi saklar. Mevcut tablolara sütun eklenmez."""
import json

SKIN = [(4, "very fair"), (12, "fair"), (22, "light olive"), (22, "olive / tan"), (16, "medium brown"), (11, "brown"), (8, "dark brown"), (5, "deep dark")]
HAIR_C = [(30, "black"), (26, "very dark brown"), (16, "dark brown"), (9, "light brown"), (6, "dark blond"), (4, "blond"), (4, "auburn red"), (5, "grey")]
EYE = [(34, "dark brown"), (34, "brown"), (12, "hazel"), (6, "green"), (8, "blue"), (6, "grey")]
HAIR_S = ["buzz cut", "short textured", "side-parted", "quiff", "short curly", "afro", "shoulder-length", "man bun", "slicked back", "bald", "skin fade", "short crop"]
BEARD = ["clean-shaven", "light stubble", "moustache", "moustache and goatee", "full short beard", "full thick beard"]
FACE = ["oval", "round", "long narrow", "square strong-jawed"]
POS = {"GK": "goalkeeper", "DEF": "defender", "MID": "midfielder", "ATT": "striker"}


def hsh(x) -> int:
    """FNV-1a 32 bit, UTF-16 kod birimleri üzerinde (JS charCodeAt ile aynı)."""
    h = 2166136261
    for i in range(0, len(b := str(x).encode("utf-16-le")), 2):
        h ^= b[i] | (b[i + 1] << 8)
        h = (h * 16777619) & 0xFFFFFFFF
    return h


def _pick(h, w, k):
    t = sum(w); v = hsh(f"{h}:{k}") % t; i = 0
    while v >= w[i]: v -= w[i]; i += 1
    return i


def look_of(pid, name: str, age: int | None = None) -> dict:
    h = hsh(f"{pid}|{name or ''}"); r = lambda k: hsh(f"{h}:{k}")
    a = age or (19 + r("age") % 16)
    skin = _pick(h, [w for w, _ in SKIN], "skin"); hc = _pick(h, [w for w, _ in HAIR_C], "hc")
    hs = r("hs") % 12
    if skin >= 5 and hs == 6 and r("x") % 3: hs = 0
    gray = min(1.0, (a - 32) / 8) if a >= 33 else 0.0
    b = r("beard") % 100
    beard = 0 if a < 21 else 0 if b < 46 else 1 if b < 62 else 2 if b < 74 else 3 if b < 84 else 4 if b < 94 else 5
    return {"skin": skin, "hairC": hc, "hs": hs, "eye": _pick(h, [w for w, _ in EYE], "eye"), "face": r("face") % 4, "brow": r("brow") % 4,
            "nose": r("nose") % 3, "mouth": r("mouth") % 3, "beard": beard, "gray": round(gray, 3), "ear": r("ear") % 2, "neck": r("neck") % 2}


def prompt_of(look: dict, age: int, position: str, region: str = "TR") -> str:
    """Yapay zekâ görsel üreticileri için tutarlı portre istemi (aynı kamera/ışık/arka plan → toplu üretimde tek tip)."""
    hair = "bald head" if look["hs"] == 9 else f"{'grey ' if look['gray'] > .5 else HAIR_C[look['hairC']][1] + ' '}{HAIR_S[look['hs']]} hair"
    nat = {"TR": "Turkish", "EN": "English"}.get(region, "")
    return (f"Photorealistic head-and-shoulders portrait of a {age}-year-old {nat} professional football {POS.get(position, 'player')}, "
            f"{SKIN[look['skin']][1]} skin tone, {FACE[look['face']]} face, {hair}, {EYE[look['eye']][1]} eyes, {BEARD[look['beard']]}, "
            "neutral confident expression, wearing a plain solid-colour football training top with no logos or text, "
            "soft studio lighting, 85mm lens, shallow depth of field, plain dark green-grey gradient background, "
            "centered framing, shoulders visible, high detail skin texture, 1:1 square, no watermark, no text")


def row(p) -> dict:
    lk = look_of(p.id, p.name, p.age)
    return {"player_id": p.id, "look": lk, "prompt": prompt_of(lk, p.age, p.position)}
