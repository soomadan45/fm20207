"""Gol dengesi: esit guc takimlar, mac basina ortalama gol, ev sahibi puani, sut/gol orani, iptal edilen gol.
python tools/balance_goals.py [mac]"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import engine
from tools.calibrate_ratings import team

def run(n):
    g = sh = off = dis = hw = dr = aw = 0
    for m in range(n):
        h, a = team(m * 2 + 1, 60, 1), team(m * 2 + 2, 60, 2)
        e1 = engine.play_half(h, a, 1, m + 1, light=True); e2 = engine.play_half(h, a, 2, m + 1, score=tuple(e1["score_after"]), light=True)
        x, y = e2["score_after"]; g += x + y; hw += x > y; dr += x == y; aw += x < y
        for e in (e1, e2):
            for p in e["phases"]:
                sh += p["outcome"] != "none"; off += p.get("stop") == "offside"; dis += bool(p.get("disallowed"))
    return {"gol/mac": g / n, "sut/mac": sh / n, "gol/sut": g / max(1, sh), "ofsayt/mac": off / n, "iptal/mac": dis / n, "ev%": 100 * hw / n, "ber%": 100 * dr / n, "dep%": 100 * aw / n}

if __name__ == "__main__":
    print({k: round(v, 3) for k, v in run(int(sys.argv[1]) if len(sys.argv) > 1 else 1500).items()})
