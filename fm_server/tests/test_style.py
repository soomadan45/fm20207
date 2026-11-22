from test_offline import sp, new_game   # noqa


def test_club_style_roundtrip(sp):
    h = new_game(sp)
    assert sp.get("/clubs/styles", headers=h).json()["styles"] == {}
    r = sp.put("/club/style", headers=h, json={"hue1": 200, "hue2": 40, "pattern": 2, "crest": 3}); assert r.status_code == 200
    st = sp.get("/clubs/styles", headers=h).json()["styles"]; assert st == {"Yerel FK": {"h1": 200, "h2": 40, "pat": 2, "crest": 3}}
    sp.put("/club/style", headers=h, json={"hue1": 10, "hue2": 20, "pattern": 0, "crest": 1})
    assert sp.get("/clubs/styles", headers=h).json()["styles"]["Yerel FK"]["h1"] == 10
    for bad in ({"hue1": 360, "hue2": 0, "pattern": 0, "crest": 0}, {"hue1": 0, "hue2": 0, "pattern": 3, "crest": 0}, {"hue1": 0, "hue2": 0, "pattern": 0, "crest": 4}, {"hue1": -1, "hue2": 0, "pattern": 0, "crest": 0}):
        assert sp.put("/club/style", headers=h, json=bad).status_code == 422
    assert sp.delete("/club/style", headers=h).status_code == 200 and sp.get("/clubs/styles", headers=h).json()["styles"] == {}
