"""Mevki bazli puan kalibrasyonu: python tools/calibrate_ratings.py [mac_sayisi]
Esit guc takimlarla cok mac oynatir; ham toplamin mevki ortalamasi (POS_E) ve sapmasi (POS_K) cikarilir."""
import sys, os, random, statistics as stt
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import engine, rating, generator

def team(seed, lvl, cid):
    sq = generator.make_squad(seed, {"GK": 1, "DEF": 4, "MID": 4, "ATT": 2}, lvl)
    pl = []
    for k, p in enumerate(sq):
        p = dict(p); p["id"] = cid * 100 + k; p["condition"] = 100; p["bonus"] = 0.0
        pl.append(p)
    return engine.TeamSetup(cid, f"T{cid}", "4-4-2", pl)

def main(n=400):
    raws = {"GK": [], "DEF": [], "MID": [], "ATT": []}; goals = []
    for m in range(n):
        h, a = team(m * 2 + 1, 60, 1), team(m * 2 + 2, 60, 2)
        e1 = engine.play_half(h, a, 1, m + 1, ref={"strict": 1.0}); e2 = engine.play_half(h, a, 2, m + 1, score=tuple(e1["score_after"]), ref={"strict": 1.0}, prior=e1["discipline"])
        goals.append(sum(e2["score_after"]))
        tot = {}
        for ev in (e1, e2):
            for ph in ev["phases"]:
                for pid, dv in ph["rt"].items(): tot[pid] = tot.get(pid, 0) + dv
        for t in (h, a):
            for p in t.players: raws[p["position"]].append(tot.get(p["id"], 0.0))
    print("gol/mac", sum(goals) / len(goals))
    for pos, xs in raws.items():
        mu, sd = stt.mean(xs), stt.pstdev(xs)
        print(pos, "E/faz=%.4f" % (mu / 30), "K=%.3f" % (0.75 / sd), "(ham ort %.3f sd %.3f)" % (mu, sd))

if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 400)
