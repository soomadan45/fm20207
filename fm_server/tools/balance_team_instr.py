"""Takim talimatlari denge testi: esit guc iki takim; bir takim ayar uygular, digeri notr.
python tools/balance_team_instr.py [mac]  -> ayar basina ortalama gol farki ve puan/mac (+ yorgunluk bedeli)"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import engine, tactics
from tools.calibrate_ratings import team

def run(n, ti):
    gd = pts = 0
    for m in range(n):
        for flip in (False, True):
            h, a = team(m * 2 + 1, 60, 1), team(m * 2 + 2, 60, 2)
            (a if flip else h).fx = tactics.team_effects((a if flip else h).players, ti)
            e1 = engine.play_half(h, a, 1, m + 1); e2 = engine.play_half(h, a, 2, m + 1, score=tuple(e1["score_after"]))
            g = e2["score_after"]; x, y = (g[1], g[0]) if flip else (g[0], g[1])
            gd += x - y; pts += 3 if x > y else 1 if x == y else 0
    return gd / (2 * n), pts / (2 * n)

if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 400
    base = run(n, {})
    print("notr vs notr: gd %.3f pts %.3f" % base)
    for k in tactics.TEAM_KEYS:
        for v in (-1, 1):
            gd, pts = run(n, {k: v})
            fx = tactics.team_effects(team(1, 60, 1).players, {k: v})
            print(f"{k:8s}{v:+d}: gd {gd - base[0]:+.3f}  puan {pts - base[1]:+.3f}  yorgunluk x{fx['fat']:.2f}")
