"""Oyuncu sprite atlas doğrulama + toplu kayıt aracı (yönerge §6.4 / §12: hücre kontrolü, alfa, pivot).
Kullanım:
  python tools/visuals_tool.py check  <klasor>                      # <klasor>/<animasyon>.png dosyalarını doğrular
  python tools/visuals_tool.py register <sunucu> <admin_anahtar> <player_id> <taban_url> [--version N] [--kit gk=URL]
Atlas: satır = yön (E,SE,S,SW,W,NW,N,NE), sütun = kare, hücre 384x512 RGBA, ayak pivotu alt-orta."""
import sys, os, json, urllib.request
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from app import visuals


def check(folder: str) -> int:
    from PIL import Image
    cw, ch = visuals.CELL; bad = 0
    for nm, a in visuals.ANIMS.items():
        f = os.path.join(folder, nm + ".png")
        if not os.path.exists(f):
            print(f"  eksik : {nm}.png" + ("" if nm in ("idle", "walk", "run", "sprint", "dribble", "pass", "shoot") else " (P1, isteğe bağlı)")); bad += nm in ("idle", "run", "walk", "sprint", "dribble", "pass", "shoot"); continue
        im = Image.open(f)
        if im.mode != "RGBA": print(f"  HATA  : {nm}.png RGBA değil ({im.mode})"); bad += 1; continue
        want = (cw * a["frames"], ch * 8)
        if im.size != want: print(f"  HATA  : {nm}.png boyut {im.size}, beklenen {want}"); bad += 1; continue
        al = im.getchannel("A"); empty = cropped = 0
        for r in range(8):
            for c in range(a["frames"]):
                box = al.crop((c * cw, r * ch, (c + 1) * cw, (r + 1) * ch)); bb = box.getbbox()
                if bb is None: empty += 1; continue
                if bb[0] <= 0 or bb[2] >= cw or bb[3] >= ch or bb[1] <= 0: cropped += 1      # hücre kenarına taşan (kırpılmış) kare
        ok = not (empty or cropped)
        print(f"  {'ok   ' if ok else 'HATA '} : {nm}.png {a['frames']}x8 kare" + (f" · boş {empty}" if empty else "") + (f" · kenara taşan {cropped}" if cropped else ""))
        bad += not ok
    print("SONUÇ:", "geçti" if not bad else f"{bad} sorun"); return 1 if bad else 0


def register(server, key, pid, base, version=1, kits=None):
    body = {"visual_version": version, "status": "approved", "manifest": {"base": base, **({"kits": kits} if kits else {})}}
    rq = urllib.request.Request(f"{server.rstrip('/')}/admin/visuals/{pid}", data=json.dumps(body).encode(), method="PUT", headers={"content-type": "application/json", "X-Admin-Key": key})
    print(urllib.request.urlopen(rq).read().decode())


if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) >= 2 and a[0] == "check": sys.exit(check(a[1]))
    if len(a) >= 5 and a[0] == "register":
        ver = int(a[a.index("--version") + 1]) if "--version" in a else 1
        kits = dict(x.split("=", 1) for x in a[a.index("--kit") + 1:a.index("--kit") + 2]) if "--kit" in a else None
        register(a[1], a[2], int(a[3]), a[4], ver, kits)
    else: print(__doc__)
