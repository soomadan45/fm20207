"""Oyuncu görsel motoru — sunucu tarafı sözleşme (2B şimdi, 3B sonra aynı veriyi kullanır).
Maç simülasyonuna DOKUNMAZ; yalnızca oyuncu kimliği (vücut tipi), kamera profili, animasyon tablosu ve
(varsa) sprite atlas / 3B model manifestini sunar. İstemci manifest yoksa yerleşik çizime düşer.
Mevcut tablolara sütun eklenmez: yeni tablo `player_visuals`."""
from .looks import hsh

VERSION = 1
CAMERAS = {
    "topdown_v1": {"pitch": "top-down", "tilt": 90, "note": "Şu anki 2B maç sahası (üstten)."},
    "broadcast_iso_v1": {"pitch": "broadcast", "tilt": 50, "note": "Hazır render sprite / 3B maç motoru için yayın açısı."},
}
CELL = [384, 512]
DIRS = ["E", "SE", "S", "SW", "W", "NW", "N", "NE"]  # 0° = +x, saat yönünde (ekran koordinatı)
# pri: küçük = yüksek öncelik. loop=False → tek seferlik; dur sn (görsel süre; maç olayının zamanını değiştirmez).
ANIMS = {
    "save":    {"pri": 1, "loop": False, "frames": 10, "fps": 10, "dur": 0.9, "gk": True},
    "shoot":   {"pri": 2, "loop": False, "frames": 8,  "fps": 14, "dur": 0.55},
    "tackle":  {"pri": 2, "loop": False, "frames": 8,  "fps": 12, "dur": 0.6},
    "celebrate": {"pri": 2, "loop": False, "frames": 10, "fps": 8, "dur": 2.4},
    "feint":   {"pri": 3, "loop": False, "frames": 8,  "fps": 12, "dur": 0.55},
    "beaten":  {"pri": 3, "loop": False, "frames": 8,  "fps": 10, "dur": 0.7},
    "fall":    {"pri": 2, "loop": False, "frames": 12, "fps": 8,  "dur": 1.6},
    "dejected": {"pri": 3, "loop": False, "frames": 8, "fps": 6,  "dur": 2.2},
    "pass":    {"pri": 3, "loop": False, "frames": 6,  "fps": 14, "dur": 0.4},
    "header":  {"pri": 3, "loop": False, "frames": 6,  "fps": 10, "dur": 0.55},
    "dribble": {"pri": 4, "loop": True,  "frames": 10, "fps": 10},
    "sprint":  {"pri": 5, "loop": True,  "frames": 8,  "fps": 12},
    "run":     {"pri": 6, "loop": True,  "frames": 8,  "fps": 10},
    "walk":    {"pri": 7, "loop": True,  "frames": 8,  "fps": 7},
    "idle":    {"pri": 8, "loop": True,  "frames": 6,  "fps": 4},
}
# Hız eşikleri: m/sn (istemcide ölçülen dağılıma göre; istemci aynı eşikleri kullanır)
THRESH = {"walk": 0.6, "run": 2.8, "sprint": 5.4}
BODIES = {  # vücut tipi → (genişlik çarpanı, boy çarpanı)
    "lean": (0.9, 1.0), "normal": (1.0, 1.0), "strong": (1.12, 1.03), "tall": (1.0, 1.08),
}


def body_of(pid, position: str) -> str:
    """İstemcideki bodyOf() ile birebir (testle doğrulanır)."""
    r = hsh(f"{pid}:body") % 100
    if position == "GK": return "tall" if r < 60 else "strong" if r < 85 else "normal"
    if position == "DEF": return "strong" if r < 40 else "tall" if r < 65 else "normal"
    if position == "ATT": return "lean" if r < 40 else "normal" if r < 80 else "strong"
    return "lean" if r < 30 else "normal"


def identity(p) -> dict:
    """Kalıcı kimlik: forma/takım değişse de yüz ve vücut değişmez."""
    return {"playerId": p.id, "visualVersion": VERSION, "body": body_of(p.id, p.position), "cameraProfile": "topdown_v1"}


def spec() -> dict:
    return {"version": VERSION, "cell": CELL, "dirs": DIRS, "cameras": CAMERAS, "anims": ANIMS, "thresh": THRESH,
            "bodies": {k: list(v) for k, v in BODIES.items()},
            "kits": ["home", "away", "third", "gk"],
            "layout": "atlas: satır = yön (DIRS sırası), sütun = kare; dosya adı <anim>.png; hücre CELL; ayak pivotu = hücre alt orta"}
