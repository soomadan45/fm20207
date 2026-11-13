"""Soyunma odasi ag analizi: oyuncular arasi bag (PairBond) degerlerinden gruplar, yalniz kalanlar, liderler ve gerilimli ciftler.
Salt okunur; veri mevcut bag sistemidir (cevrim ici ve cevrimdisi ayni)."""
from sqlalchemy import select
from . import models, market

EDGE_MIN = 35      # grafikte cizilen en dusuk bag
GROUP_MIN = 55     # ayni grup sayilan bag
TENSION_MAX = 28   # gerilimli cift
ISOLATED_MAX = 30  # ortalama bag bunun altindaysa "yalniz"
LEADER_MIN = 15


def network(db, club) -> dict:
    ps = market.squad(db, club.id)
    ids = {p.id for p in ps}
    lu = db.get(models.Lineup, club.id)
    xi = set(lu.starters) if lu and lu.starters else set()
    bonds = [b for b in db.scalars(select(models.PairBond).where(models.PairBond.club_id == club.id)).all() if b.player_a in ids and b.player_b in ids]
    adj = {i: {} for i in ids}
    for b in bonds: adj[b.player_a][b.player_b] = b.value; adj[b.player_b][b.player_a] = b.value
    avg = {i: (sum(v.values()) / len(v) if v else 0.0) for i, v in adj.items()}
    # gruplar: GROUP_MIN ve ustu baglarla bagli bilesenler
    seen, groups = set(), []
    for i in ids:
        if i in seen: continue
        comp, stack = [], [i]; seen.add(i)
        while stack:
            u = stack.pop(); comp.append(u)
            for v, val in adj[u].items():
                if val >= GROUP_MIN and v not in seen: seen.add(v); stack.append(v)
        if len(comp) >= 2: groups.append(sorted(comp))
    groups.sort(key=len, reverse=True)
    gid = {}
    for n, g in enumerate(groups):
        for i in g: gid[i] = n
    nodes = [{"id": p.id, "name": p.name, "position": p.position, "xi": p.id in xi, "avg": round(avg[p.id], 1), "group": gid.get(p.id),
              "leader": (p.personality or {}).get("leadership", 0) >= LEADER_MIN, "injured": p.injured_matches > 0} for p in ps]
    edges = [{"a": b.player_a, "b": b.player_b, "v": round(b.value, 1)} for b in bonds if b.value >= EDGE_MIN]
    pool = [n for n in nodes if n["xi"]] or nodes
    isolated = [n["id"] for n in pool if n["avg"] < ISOLATED_MAX and len(ps) > 1]
    tension = [[b.player_a, b.player_b] for b in bonds if b.value < TENSION_MAX and b.player_a in xi and b.player_b in xi]
    hubs = [n["id"] for n in sorted(nodes, key=lambda n: -n["avg"])[:3] if n["avg"] > 0]
    tips = []
    xi_groups = {gid.get(i) for i in xi if gid.get(i) is not None}
    if tension: tips.append(f"İlk 11'de {len(tension)} gerilimli çift var; birlikte oynatmak bağlarını daha da düşürür.")
    if len(xi_groups) >= 2 and len([i for i in xi if gid.get(i) is not None]) >= 6: tips.append("İlk 11 birden fazla gruba bölünmüş; tek bir çekirdek grubu büyütmek uyumu artırır.")
    if isolated: tips.append(f"{len(isolated)} oyuncu takıma yeterince bağlanmamış; süre ve rotasyon bağ kurmasına yardım eder.")
    if not any(n["leader"] for n in nodes): tips.append("Kadroda belirgin bir lider yok (liderlik 15+); kaptan seçimi bu yüzden önemli.")
    if not tips: tips.append("Soyunma odası dengeli görünüyor.")
    return {"nodes": nodes, "edges": edges, "groups": groups, "isolated": isolated, "tension": tension, "hubs": hubs, "tips": tips,
            "thresholds": {"edge": EDGE_MIN, "group": GROUP_MIN, "tension": TENSION_MAX}}
