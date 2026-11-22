from test_offline import sp, new_game   # noqa
from app import models
from app.db import SessionLocal


def test_club_history(sp):
    h = new_game(sp)
    g = sp.get("/club/history", headers=h).json()
    assert g["titles"] == 0 and g["trophies"] == [] and g["seasons"] == [] and g["totals"]["played"] == 0 and g["records"]["biggest_win"] is None
    for _ in range(3): sp.post("/sp/advance", headers=h)
    g = sp.get("/club/history", headers=h).json(); T = g["totals"]
    assert T["played"] == T["won"] + T["drawn"] + T["lost"] and T["played"] >= 1
    if T["lost"]: assert g["records"]["biggest_loss"]["ga"] > g["records"]["biggest_loss"]["gf"]
    # geçmiş sezon ekle: şampiyonluk + kupa
    db = SessionLocal()
    try:
        me = db.query(models.Club).filter(models.Club.name == "Yerel FK").one(); lg = db.get(models.League, me.league_id)
        past = lg.season - 1
        db.add(models.Standing(league_id=lg.id, season=past, club_id=me.id, played=34, won=30, drawn=2, lost=2, goals_for=90, goals_against=20, points=92))
        other = db.query(models.Club).filter(models.Club.league_id == lg.id, models.Club.id != me.id).first()
        db.add(models.Standing(league_id=lg.id, season=past, club_id=other.id, played=34, won=20, drawn=5, lost=9, goals_for=60, goals_against=40, points=65))
        db.add(models.Competition(region_id=lg.region_id, season=past, tier="KUP", stage="done", season_start=lg.season_start or __import__("datetime").datetime(2027, 1, 1), champion_id=me.id))
        db.commit()
    finally: db.close()
    g = sp.get("/club/history", headers=h).json()
    assert g["titles"] == 1 and g["seasons"][0]["rank"] == 1 and g["seasons"][0]["points"] == 92
    assert {t["kind"] for t in g["trophies"]} == {"league", "cup"} and all(t["season"] == past for t in g["trophies"])
